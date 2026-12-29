"""Stores discovered businesses, merges duplicates and records why."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import case, delete, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.errors import AppError, not_found
from app.models import (
    Business,
    BusinessEvidence,
    BusinessIdentifier,
    BusinessLocation,
    BusinessSegment,
    DuplicateCandidate,
    ResearchRun,
    ReviewerNote,
    RunBusiness,
    SegmentMember,
    SourceDocument,
    VerificationResult,
)
from app.services import evidence
from app.services.entity_resolution import Decision, Profile, normalise_name, pair, resolve
from app.services.geography import geography


@dataclass(frozen=True)
class FoundPlace:
    town: str
    district: str
    location_type: str  # registered_office, unknown (an office of unstated kind) or service_area
    pin: str | None = None
    address_key: str | None = None

    @property
    def is_office(self) -> bool:
        return self.location_type != "service_area"


@dataclass
class FoundBusiness:
    """One business as one source describes it."""

    source_key: str
    name: str
    places: list[FoundPlace]
    claims: list[tuple[evidence.Claim, SourceDocument]]
    discovered_via: str
    business_type: str = "unknown"
    services: list[str] = field(default_factory=list)
    website_url: str | None = None
    owns_source: bool = False
    # (issuer, type, value)
    identifiers: list[tuple[str, str, str]] = field(default_factory=list)


async def save_found(session: AsyncSession, run_id: UUID, found: FoundBusiness) -> UUID:
    """Store one business. Reading the same source again, now or in a later run, adds nothing twice."""
    if not found.places:
        raise ValueError("a business needs evidence of being in or serving the area")
    office = next((p for p in found.places if p.is_office), None)
    main = office or found.places[0]
    values = {
        "canonical_name": found.name,
        "normalized_name": normalise_name(found.name),
        "business_type": found.business_type,
        "website_url": found.website_url,
        "district": main.district,
        "city": main.town,
        "state": geography().state,
        "service_categories": found.services,
    }
    written = (
        await session.execute(
            insert(Business)
            .values(extraction_key=f"{found.source_key}|{normalise_name(found.name)}", **values)
            .on_conflict_do_update(index_elements=[Business.extraction_key], set_={"updated_at": func.now()})
            .returning(Business.id, Business.created_at == Business.updated_at)
        )
    ).one()
    original_id, is_new = written
    business_id = await canonical_id(session, original_id)
    # Two steps of one run must not merge and extend the same record at once.
    business = await session.get_one(Business, business_id, with_for_update=True)
    _fill_gaps(business, found.business_type, found.services, found.website_url)

    first_source = found.claims[0][1].id
    for place in found.places:
        await session.execute(
            insert(BusinessLocation)
            .values(
                business_id=business_id,
                location_type=place.location_type,
                town=place.town,
                district=place.district,
                state=geography().state,
                pin_code=place.pin,
                address_key=place.address_key,
                is_primary=place is main,
                source_document_id=first_source,
            )
            .on_conflict_do_nothing()
        )
    for issuer, kind, value in found.identifiers:
        await session.execute(
            insert(BusinessIdentifier)
            .values(
                business_id=business_id,
                issuer=issuer,
                identifier_type=kind,
                value=value,
                source_document_id=first_source,
            )
            .on_conflict_do_nothing()
        )
    owner = found.name if found.owns_source else None
    for claim, source in found.claims:
        await save_claim(session, run_id, business_id, original_id, claim, source, owner)
    link = insert(RunBusiness).values(
        research_run_id=run_id,
        business_id=business_id,
        discovered_via=found.discovered_via,
        is_new=is_new,
        area_match="based_in" if office else "serves",
    )
    await session.execute(
        link.on_conflict_do_update(
            index_elements=[RunBusiness.research_run_id, RunBusiness.business_id],
            set_={"area_match": _better_match(RunBusiness.area_match, link.excluded.area_match)},
        )
    )
    return business_id


def _better_match(a: Any, b: Any) -> Any:
    return case((or_(a == "based_in", b == "based_in"), "based_in"), else_="serves")


async def save_claim(
    session: AsyncSession,
    run_id: UUID,
    business_id: UUID,
    original_id: UUID,
    claim: evidence.Claim,
    source: SourceDocument,
    owner: str | None,
) -> bool:
    """Returns whether it was new."""
    level, basis = evidence.authenticity(source, owner=owner)
    # A claim that names its own basis for a date does not take the date of the page.
    dated = source.published_at.date() if source.published_at else None
    if claim.date_basis is not None:
        dated = claim.dated
    added = await session.execute(
        insert(BusinessEvidence)
        .values(
            business_id=business_id,
            original_business_id=original_id,
            source_document_id=source.id,
            research_run_id=run_id,
            claim_type=claim.type,
            claim_value=claim.value,
            evidence_excerpt=claim.excerpt,
            source_url=source.source_url,
            evidence_status=claim.status,
            source_authenticity=level,
            authenticity_basis=basis,
            claim_grounding=claim.grounding,
            grounding_basis=claim.grounding_basis,
            information_freshness=evidence.freshness(dated, datetime.now(UTC).date()),
            evidence_date=dated,
            date_basis=claim.date_basis or source.date_basis,
            retrieved_at=source.retrieved_at,
        )
        .on_conflict_do_nothing()
        .returning(BusinessEvidence.id)
    )
    return added.first() is not None


async def canonical_id(session: AsyncSession, business_id: UUID) -> UUID:
    """The record this one was merged into, or itself."""
    seen = {business_id}
    while (
        target := await session.scalar(select(Business.merged_into_id).where(Business.id == business_id))
    ) is not None:
        if target in seen:
            raise RuntimeError("merge chain has a loop")
        seen.add(target)
        business_id = target
    return business_id


# --- Duplicates --------------------------------------------------------------


async def resolve_duplicates(session: AsyncSession, run_id: UUID) -> list[UUID]:
    """Compare this run's businesses with every known one. Returns the kept record of each merge.

    Pairs that need a person are stored as undecided.
    """
    await _merge_one_at_a_time(session)
    profiles = await _profiles(session)
    fresh = set(await session.scalars(select(RunBusiness.business_id).where(RunBusiness.research_run_id == run_id)))
    result = resolve(profiles, fresh, await _settled_pairs(session))
    for item in result.merges:
        await _record(session, run_id, item.keep, item.drop, item.decision, "auto_merged")
        await merge(session, keep=item.keep, drop=item.drop)
    for left, right, decision in result.reviews:
        await _record(session, run_id, left, right, decision, "pending")
    return [item.keep for item in result.merges]


async def _merge_one_at_a_time(session: AsyncSession) -> None:
    """Two runs or two people must not join the same records in opposite directions. Held until commit."""
    await session.execute(select(func.pg_advisory_xact_lock(7272742)))


async def _profiles(session: AsyncSession, only: Iterable[UUID] | None = None) -> list[Profile]:
    wanted = [Business.merged_into_id.is_(None)] + ([Business.id.in_(list(only))] if only is not None else [])
    rows = (
        await session.execute(select(Business.id, Business.canonical_name, Business.created_at).where(*wanted))
    ).all()
    registrations: dict[UUID, set[tuple[str, str, str]]] = {}
    domains: dict[UUID, set[str]] = {}
    for owner, issuer, kind, value in await session.execute(
        select(
            BusinessIdentifier.business_id,
            BusinessIdentifier.issuer,
            BusinessIdentifier.identifier_type,
            BusinessIdentifier.value,
        )
    ):
        if kind == "web_domain":
            domains.setdefault(owner, set()).add(value)
        else:
            registrations.setdefault(owner, set()).add((issuer, kind, value))
    addresses: dict[UUID, set[str]] = {}
    for owner, key in await session.execute(
        select(BusinessLocation.business_id, BusinessLocation.address_key).where(
            BusinessLocation.address_key.is_not(None)
        )
    ):
        addresses.setdefault(owner, set()).add(key or "")
    return [
        Profile(
            id=i,
            name=name,
            created_at=created,
            registrations=frozenset(registrations.get(i, ())),
            domains=frozenset(domains.get(i, ())),
            address_keys=frozenset(addresses.get(i, ())),
        )
        for i, name, created in rows
    ]


async def _settled_pairs(session: AsyncSession) -> set[tuple[UUID, UUID]]:
    """Pairs a person has decided on, or is still being asked about."""
    rows = await session.execute(
        select(DuplicateCandidate.business_a_id, DuplicateCandidate.business_b_id).where(
            DuplicateCandidate.decision.in_(("pending", "kept_separate"))
        )
    )
    return {pair(a, b) for a, b in rows}


async def _record(session: AsyncSession, run_id: UUID, a: UUID, b: UUID, decision: Decision, outcome: str) -> None:
    left, right = pair(a, b)
    await session.execute(
        insert(DuplicateCandidate)
        .values(
            research_run_id=run_id,
            business_a_id=left,
            business_b_id=right,
            name_similarity=decision.similarity,
            rule=decision.rule,
            signals=decision.signals,
            decision=outcome,
            decided_at=func.now() if outcome == "auto_merged" else None,
        )
        .on_conflict_do_nothing()
    )


async def merge(session: AsyncSession, *, keep: UUID, drop: UUID) -> None:
    """Move everything known about one record to another. The dropped record stays and points to the kept one."""
    rows = await session.scalars(
        select(Business).where(Business.id.in_((keep, drop))).order_by(Business.id).with_for_update()
    )
    records = {b.id: b for b in rows}
    kept, dropped = records[keep], records[drop]
    if kept.merged_into_id or dropped.merged_into_id:
        raise AppError(409, "already_merged", "One of these businesses has already been merged.")

    # One result for each run and business: the kept record's stays and is worked out again by the caller.
    in_run = select(VerificationResult.research_run_id).where(VerificationResult.business_id == keep)
    await session.execute(
        delete(VerificationResult).where(
            VerificationResult.business_id == drop, VerificationResult.research_run_id.in_(in_run)
        )
    )
    for owned in (BusinessEvidence, VerificationResult, ReviewerNote):
        await session.execute(update(owned).where(owned.business_id == drop).values(business_id=keep))
    # Copy what the kept record lacks, then remove the rest.
    location, identifier = BusinessLocation.__table__.c, BusinessIdentifier.__table__.c
    for table, columns, changes in (
        (BusinessLocation, location, {"business_id": keep, "is_primary": False}),
        (BusinessIdentifier, identifier, {"business_id": keep}),
    ):
        copied = [c for c in columns if c.name not in ("id", "created_at")]
        for row in (await session.execute(select(*copied).where(columns.business_id == drop))).mappings().all():
            await session.execute(insert(table).values(**{**row, **changes}).on_conflict_do_nothing())
        await session.execute(delete(table).where(columns.business_id == drop))
    for link in list(await session.scalars(select(RunBusiness).where(RunBusiness.business_id == drop))):
        moved = insert(RunBusiness).values(
            research_run_id=link.research_run_id,
            business_id=keep,
            discovered_via=link.discovered_via,
            is_new=False,  # The kept business was known before this run, or it would have its own link.
            area_match=link.area_match,
            selected_for_verification=link.selected_for_verification,
            selection_reason=link.selection_reason,
            verification_result_id=link.verification_result_id,
            evidence_checked_at=link.evidence_checked_at,
        )
        await session.execute(
            moved.on_conflict_do_update(
                index_elements=[RunBusiness.research_run_id, RunBusiness.business_id],
                set_={
                    "area_match": _better_match(RunBusiness.area_match, moved.excluded.area_match),
                    "is_new": RunBusiness.is_new if link.is_new else False,
                    "selected_for_verification": or_(
                        RunBusiness.selected_for_verification, moved.excluded.selected_for_verification
                    ),
                    **{
                        name: func.coalesce(getattr(RunBusiness, name), moved.excluded[name])
                        for name in ("selection_reason", "verification_result_id", "evidence_checked_at")
                    },
                },
            )
        )
        await session.delete(link)

    await _move_to_segments(session, keep=keep, drop=drop)
    await _repoint_pairs(session, keep=keep, drop=drop)
    _fill_gaps(kept, dropped.business_type, dropped.service_categories, dropped.website_url)
    dropped.merged_into_id = keep
    await session.flush()


async def _move_to_segments(session: AsyncSession, *, keep: UUID, drop: UUID) -> None:
    """The kept record takes the place in a campaign group, unless it already has one in that run."""
    member, group = aliased(SegmentMember), aliased(BusinessSegment)
    has_place = (
        select(member.id)
        .join(group, group.id == member.segment_id)
        .where(member.business_id == keep, group.research_run_id == BusinessSegment.research_run_id)
        .exists()
    )
    free = select(BusinessSegment.id).where(~has_place)
    await session.execute(
        update(SegmentMember)
        .where(SegmentMember.business_id == drop, SegmentMember.segment_id.in_(free))
        .values(business_id=keep)
        .execution_options(synchronize_session=False)
    )
    await session.execute(delete(SegmentMember).where(SegmentMember.business_id == drop))


def _fill_gaps(business: Business, business_type: str, services: Sequence[str], website: str | None) -> None:
    """A later source may say more. What is already known stays."""
    business.website_url = business.website_url or website
    if business.business_type == "unknown":
        business.business_type = business_type
    business.service_categories = list(dict.fromkeys([*business.service_categories, *services]))


async def _repoint_pairs(session: AsyncSession, *, keep: UUID, drop: UUID) -> None:
    """Open questions and decisions about the dropped record now concern the kept one."""
    open_or_separate = DuplicateCandidate.decision.in_(("pending", "kept_separate"))
    a, b = DuplicateCandidate.business_a_id, DuplicateCandidate.business_b_id
    involved = list(
        await session.scalars(
            select(DuplicateCandidate).where(open_or_separate, or_(a.in_((keep, drop)), b.in_((keep, drop))))
        )
    )
    by_pair: dict[tuple[UUID, UUID], DuplicateCandidate] = {}
    # A decision by a person comes before an open question about the same pair.
    for candidate in sorted(involved, key=lambda c: (c.decision != "kept_separate", c.created_at, c.id)):
        left, right = (keep if i == drop else i for i in (candidate.business_a_id, candidate.business_b_id))
        if left == right or pair(left, right) in by_pair:
            await session.delete(candidate)
        else:
            by_pair[pair(left, right)] = candidate
    await session.flush()  # Remove rows first: two of them may be about to become the same pair.
    for (left, right), candidate in by_pair.items():
        candidate.business_a_id, candidate.business_b_id = left, right
    await session.flush()


async def decide_duplicate(session: AsyncSession, candidate_id: UUID, user_id: UUID, same: bool) -> list[UUID]:
    """A person says whether two records are the same business. Returns the records whose scores may change."""
    await _merge_one_at_a_time(session)
    candidate = await session.get(DuplicateCandidate, candidate_id)
    if candidate is None:
        raise not_found("Duplicate suggestion")
    if candidate.decision != "pending":
        raise AppError(409, "already_decided", "Someone has already decided on this pair.")
    candidate.decision = "human_merged" if same else "kept_separate"
    candidate.decided_by, candidate.decided_at = user_id, datetime.now(UTC)
    await session.flush()
    affected = [candidate.business_a_id, candidate.business_b_id]
    if same:
        a, b = await _profiles(session, only=(candidate.business_a_id, candidate.business_b_id))
        keep, drop = sorted((a, b), key=lambda p: (not p.registrations, p.created_at, p.id))
        await merge(session, keep=keep.id, drop=drop.id)
        for run_id in list(
            await session.scalars(select(RunBusiness.research_run_id).where(RunBusiness.business_id == keep.id))
        ):
            await count_discovered(session, run_id)
        affected = [keep.id]
    return affected


async def undecided_in_run(session: AsyncSession, run_id: UUID) -> list[DuplicateCandidate]:
    """Pairs waiting for a person that involve a business this run found."""
    in_run = exists().where(
        RunBusiness.research_run_id == run_id,
        or_(
            RunBusiness.business_id == DuplicateCandidate.business_a_id,
            RunBusiness.business_id == DuplicateCandidate.business_b_id,
        ),
    )
    return list(
        await session.scalars(
            select(DuplicateCandidate)
            .where(DuplicateCandidate.decision == "pending", in_run)
            .order_by(DuplicateCandidate.name_similarity.desc(), DuplicateCandidate.id)
        )
    )


async def at_least(session: AsyncSession, run_id: UUID, undecided: Iterable[DuplicateCandidate]) -> int:
    """How many different businesses the run found if every undecided pair is one business."""
    ids = await session.scalars(select(RunBusiness.business_id).where(RunBusiness.research_run_id == run_id))
    return len(set(duplicate_groups(ids, undecided).values()))


def duplicate_groups(ids: Iterable[UUID], undecided: Iterable[DuplicateCandidate]) -> dict[UUID, UUID]:
    """Which businesses would be one if every undecided pair were. Each group is named after one member."""
    groups = {i: i for i in ids}

    def leader(i: UUID) -> UUID:
        while groups[i] != i:
            i = groups[i]
        return i

    for candidate in undecided:
        a, b = candidate.business_a_id, candidate.business_b_id
        if a in groups and b in groups:
            groups[leader(a)] = leader(b)
    return {i: leader(i) for i in groups}


async def count_discovered(session: AsyncSession, run_id: UUID) -> int:
    total = (
        await session.scalar(select(func.count()).select_from(RunBusiness).where(RunBusiness.research_run_id == run_id))
        or 0
    )
    await session.execute(update(ResearchRun).where(ResearchRun.id == run_id).values(total_businesses_discovered=total))
    return total
