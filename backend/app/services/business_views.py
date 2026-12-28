"""Reads businesses, their evidence and undecided duplicates for the screens."""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AppError, not_found
from app.models import (
    AcquisitionGoal,
    Business,
    BusinessEvidence,
    BusinessIdentifier,
    BusinessLocation,
    DuplicateCandidate,
    ResearchRun,
    ReviewerNote,
    RunBusiness,
    SourceDocument,
    User,
    VerificationResult,
)
from app.schemas.businesses import (
    BusinessDetail,
    BusinessListItem,
    BusinessSort,
    DuplicatePair,
    DuplicateSide,
    Evidence,
    Identifier,
    Location,
    Note,
    SeenInRun,
    Source,
    Verification,
)
from app.services.businesses import canonical_id, undecided_in_run
from app.services.redaction import clean

_SOURCES = (
    select(func.count(func.distinct(SourceDocument.canonical_url)))
    .join(BusinessEvidence, BusinessEvidence.source_document_id == SourceDocument.id)
    .where(BusinessEvidence.business_id == Business.id)
    .correlate(Business)
    .scalar_subquery()
)
_HAS_OFFICE = exists().where(
    BusinessLocation.business_id == Business.id, BusinessLocation.location_type != "service_area"
)
_IN_DOUBT = exists().where(
    DuplicateCandidate.decision == "pending",
    or_(DuplicateCandidate.business_a_id == Business.id, DuplicateCandidate.business_b_id == Business.id),
)
_ORDER: dict[str, list[ColumnElement[Any]]] = {
    "trust_score": [Business.evidence_trust_score.desc().nulls_last()],
    "fit_score": [Business.partnership_fit_score.desc().nulls_last()],
    "sources": [_SOURCES.desc()],
    "newest": [Business.created_at.desc()],
    "name": [],
}


async def list_businesses(
    session: AsyncSession,
    *,
    run_id: UUID | None,
    district: str | None,
    state: str | None,
    area_match: str | None,
    verification_status: str | None,
    min_trust_score: Decimal | None,
    min_fit_score: Decimal | None,
    search: str | None,
    sort: BusinessSort,
    offset: int,
    limit: int,
) -> tuple[list[BusinessListItem], int]:
    where: list[ColumnElement[bool]] = [Business.merged_into_id.is_(None)]
    if run_id:
        where.append(exists().where(RunBusiness.business_id == Business.id, RunBusiness.research_run_id == run_id))
    if district:
        # A business can work in both districts, so every location counts.
        where.append(exists().where(BusinessLocation.business_id == Business.id, BusinessLocation.district == district))
    if state:
        where.append(func.lower(Business.state) == state.lower())
    if area_match:
        where.append(_HAS_OFFICE if area_match == "based_in" else ~_HAS_OFFICE)
    if verification_status:
        where.append(Business.verification_status == verification_status)
    if min_trust_score is not None:
        where.append(Business.evidence_trust_score >= min_trust_score)
    if min_fit_score is not None:
        where.append(Business.partnership_fit_score >= min_fit_score)
    if search:
        where.append(Business.canonical_name.icontains(search, autoescape=True))

    total = await session.scalar(select(func.count()).select_from(Business).where(*where)) or 0
    rows = await session.execute(
        select(Business, _SOURCES, _HAS_OFFICE, _IN_DOUBT)
        .where(*where)
        .order_by(*_ORDER[sort], func.lower(Business.canonical_name), Business.id)
        .offset(offset)
        .limit(limit)
    )
    return [_item(*row) for row in rows], total


def _item(business: Business, sources: int, has_office: bool, in_doubt: bool) -> BusinessListItem:
    return BusinessListItem(
        id=business.id,
        name=business.canonical_name,
        business_type=business.business_type,
        town=business.city,
        district=business.district,
        area_match="based_in" if has_office else "serves",
        website_url=business.website_url,
        evidence_trust_score=business.evidence_trust_score,
        partnership_fit_score=business.partnership_fit_score,
        verification_status=business.verification_status,
        sources=sources,
        possible_duplicate=in_doubt,
        last_verified_at=business.last_verified_at,
    )


async def business_detail(session: AsyncSession, business_id: UUID) -> BusinessDetail:
    """A link to a record that was merged shows the record it was merged into."""
    business_id = await canonical_id(session, business_id)
    row = (
        await session.execute(select(Business, _SOURCES, _HAS_OFFICE, _IN_DOUBT).where(Business.id == business_id))
    ).one_or_none()
    if row is None:
        raise not_found("Business")
    business = row[0]
    locations = await session.scalars(
        select(BusinessLocation)
        .where(BusinessLocation.business_id == business_id)
        .order_by(BusinessLocation.is_primary.desc(), BusinessLocation.created_at, BusinessLocation.id)
    )
    identifiers = await session.scalars(
        select(BusinessIdentifier)
        .where(BusinessIdentifier.business_id == business_id)
        .order_by(BusinessIdentifier.identifier_type, BusinessIdentifier.value)
    )
    merged = await session.scalars(
        select(Business.canonical_name).where(Business.merged_into_id == business_id).order_by(Business.created_at)
    )
    runs = await session.execute(
        select(RunBusiness, AcquisitionGoal.original_goal)
        .join(ResearchRun, ResearchRun.id == RunBusiness.research_run_id)
        .join(AcquisitionGoal, AcquisitionGoal.id == ResearchRun.goal_id)
        .where(RunBusiness.business_id == business_id)
        .order_by(RunBusiness.created_at.desc())
    )
    return BusinessDetail(
        **_item(*row).model_dump(),
        state=business.state,
        services=business.service_categories,
        locations=[Location.model_validate(x) for x in locations],
        identifiers=[Identifier.model_validate(x) for x in identifiers],
        merged_names=list(dict.fromkeys(merged)),
        runs=[
            SeenInRun(
                run_id=link.research_run_id,
                goal=goal,
                discovered_via=link.discovered_via,
                is_new=link.is_new,
                selection_reason=link.selection_reason,
                evidence_checked_at=link.evidence_checked_at,
                created_at=link.created_at,
            )
            for link, goal in runs
        ],
        notes=await _notes(session, business_id),
        created_at=business.created_at,
    )


async def _notes(session: AsyncSession, business_id: UUID) -> list[Note]:
    rows = await session.execute(
        select(ReviewerNote, User)
        .join(User, User.id == ReviewerNote.author_id)
        .where(ReviewerNote.business_id == business_id)
        .order_by(ReviewerNote.created_at.desc(), ReviewerNote.id)
    )
    return [
        Note(id=n.id, author=user.full_name or user.email, note=n.note, created_at=n.created_at) for n, user in rows
    ]


async def add_note(session: AsyncSession, business_id: UUID, author_id: UUID, text: str) -> None:
    business_id = await canonical_id(session, business_id)
    if await session.get(Business, business_id) is None:
        raise not_found("Business")
    if clean(text) != text:
        raise AppError(422, "contact_info_rejected", "Remove phone numbers, email addresses and personal names.")
    session.add(ReviewerNote(business_id=business_id, author_id=author_id, note=text))
    await session.flush()


async def business_verifications(session: AsyncSession, business_id: UUID) -> list[Verification]:
    """Newest first. Empty if no run has checked the business in depth."""
    business_id = await canonical_id(session, business_id)
    if await session.get(Business, business_id) is None:
        raise not_found("Business")
    rows = await session.execute(
        select(VerificationResult, AcquisitionGoal.original_goal)
        .join(ResearchRun, ResearchRun.id == VerificationResult.research_run_id)
        .join(AcquisitionGoal, AcquisitionGoal.id == ResearchRun.goal_id)
        .where(VerificationResult.business_id == business_id)
        .order_by(ResearchRun.created_at.desc())
    )
    return [
        Verification(
            id=r.id,
            run_id=r.research_run_id,
            goal=goal,
            status=r.verification_status,
            status_reason=r.status_reason,
            evidence_trust_score=r.evidence_trust_score,
            partnership_fit_score=r.partnership_fit_score,
            trust_breakdown=r.trust_breakdown,
            fit_breakdown=r.fit_breakdown,
            summary=r.verification_summary,
            mismatches=r.mismatches,
            missing_evidence=r.missing_evidence,
            recommendation=r.recommendation,
            scoring_version=r.scoring_version,
            verified_at=r.verified_at,
        )
        for r, goal in rows
    ]


async def business_evidence(session: AsyncSession, business_id: UUID) -> list[Evidence]:
    """A quote that several runs found is listed once: from the run behind the current score, or else the newest."""
    business_id = await canonical_id(session, business_id)
    if await session.get(Business, business_id) is None:
        raise not_found("Business")
    scored_run = await session.scalar(
        select(VerificationResult.research_run_id)
        .where(VerificationResult.business_id == business_id)
        .order_by(VerificationResult.verified_at.desc())
        .limit(1)
    )
    found = await session.execute(
        select(BusinessEvidence, SourceDocument, ResearchRun.created_at)
        .join(SourceDocument, SourceDocument.id == BusinessEvidence.source_document_id)
        .join(ResearchRun, ResearchRun.id == BusinessEvidence.research_run_id)
        .where(BusinessEvidence.business_id == business_id)
        .order_by(BusinessEvidence.claim_type, BusinessEvidence.created_at, BusinessEvidence.id)
    )
    rows, best = [], dict[tuple[str, str, str], tuple[bool, datetime]]()
    for item, source, started in found:
        quote = (item.claim_type, item.source_url, item.evidence_excerpt)
        rank = (item.research_run_id == scored_run, started)
        best[quote] = max(rank, best.get(quote, rank))
        rows.append((item, source, quote, rank))
    return [
        Evidence(
            id=item.id,
            claim_type=item.claim_type,
            claim_value=item.claim_value,
            excerpt=item.evidence_excerpt,
            status=item.evidence_status,
            source_name=source.source_name,
            source_type=source.source_type,
            source_url=item.source_url,
            access_mode=source.access_mode,
            authenticity=item.source_authenticity,
            authenticity_basis=item.authenticity_basis,
            grounding=item.claim_grounding,
            grounding_basis=item.grounding_basis,
            freshness=item.information_freshness,
            evidence_date=item.evidence_date,
            date_basis=item.date_basis,
            retrieved_at=item.retrieved_at,
        )
        for item, source, quote, rank in rows
        if best[quote] == rank
    ]


async def undecided_duplicates(session: AsyncSession, run_id: UUID) -> list[DuplicatePair]:
    if await session.get(ResearchRun, run_id) is None:
        raise not_found("Research run")
    pairs = await undecided_in_run(session, run_id)
    sides = await _sides(session, [i for c in pairs for i in (c.business_a_id, c.business_b_id)])
    return [
        DuplicatePair(
            id=candidate.id,
            rule=candidate.rule,
            name_similarity=candidate.name_similarity,
            signals=candidate.signals,
            left=sides[candidate.business_a_id],
            right=sides[candidate.business_b_id],
        )
        for candidate in sorted(pairs, key=lambda c: (sides[c.business_a_id].name.lower(), c.id))
    ]


async def _sides(session: AsyncSession, ids: Sequence[UUID]) -> dict[UUID, DuplicateSide]:
    names: dict[UUID, list[str]] = {}
    for business_id, name in await session.execute(
        select(BusinessEvidence.business_id, SourceDocument.source_name)
        .join(SourceDocument, SourceDocument.id == BusinessEvidence.source_document_id)
        .where(BusinessEvidence.business_id.in_(ids))
        .distinct()
        .order_by(SourceDocument.source_name)
    ):
        names.setdefault(business_id, []).append(name)
    return {
        b.id: DuplicateSide(
            id=b.id,
            name=b.canonical_name,
            town=b.city,
            district=b.district,
            website_url=b.website_url,
            source_names=names.get(b.id, []),
        )
        for b in await session.scalars(select(Business).where(Business.id.in_(ids)))
    }


async def run_sources(
    session: AsyncSession, run_id: UUID, *, status: str | None, offset: int, limit: int
) -> tuple[list[Source], int]:
    if await session.get(ResearchRun, run_id) is None:
        raise not_found("Research run")
    where = and_(
        SourceDocument.research_run_id == run_id,
        *([SourceDocument.extraction_status == status] if status else []),
    )
    total = await session.scalar(select(func.count()).select_from(SourceDocument).where(where)) or 0
    rows = await session.scalars(
        select(SourceDocument)
        .where(where)
        # Sources that led to a business first.
        .order_by(SourceDocument.extraction_status != "extracted", SourceDocument.source_name, SourceDocument.id)
        .offset(offset)
        .limit(limit)
    )
    return [
        Source(
            id=s.id,
            source_name=s.source_name,
            source_type=s.source_type,
            source_url=s.source_url,
            title=str(s.extracted_content.get("title") or s.canonical_url),
            access_mode=s.access_mode,
            extraction_status=s.extraction_status,
            note=s.error_message,
            published_at=s.published_at,
            retrieved_at=s.retrieved_at,
        )
        for s in rows
    ], total
