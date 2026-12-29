"""Chooses which businesses to check in depth and stores their scores."""

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from typing import Any
from uuid import UUID

from pydantic_core import to_jsonable_python
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.graph.contracts import SearchPlan
from app.models import (
    Business,
    BusinessEvidence,
    BusinessIdentifier,
    BusinessLocation,
    ResearchRun,
    RunBusiness,
    SourceDocument,
    VerificationResult,
)
from app.services.businesses import duplicate_groups, undecided_in_run
from app.services.evidence_check import Firm
from app.services.scoring import Assessment, Doubt, Item, Subject, assess, rules, states_installation
from app.sources.publishers import is_ignored, publisher_of, registers

# --- Choosing -----------------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    id: UUID
    name: str
    area_match: str
    kind: str
    # The trust score on the evidence found so far.
    first_score: int
    # Records that may be the same business share a cluster.
    cluster: UUID


def choose(candidates: Iterable[Candidate], *, most: int, weak: int) -> list[tuple[UUID, str]]:
    """A spread of firms rather than the best ones, each with the reason it was chosen."""
    clusters: dict[UUID, Candidate] = {}
    for candidate in sorted(candidates, key=lambda c: (-c.first_score, c.name.lower(), c.id)):
        clusters.setdefault(candidate.cluster, candidate)
    ranked = list(clusters.values())
    if len(ranked) <= most:
        return [(c.id, "The run found few enough businesses to check all of them.") for c in ranked]

    groups: dict[tuple[str, str], list[Candidate]] = {}
    for candidate in ranked:
        groups.setdefault((candidate.area_match, candidate.kind), []).append(candidate)
    chosen: list[tuple[UUID, str]] = []
    while len(chosen) < most - weak:
        for (area, kind), members in groups.items():
            if members and len(chosen) < most - weak:
                candidate = members.pop(0)
                where = "based in the area" if area == "based_in" else "that serve the area"
                reason = f"Among the strongest firms {where} ({_KINDS.get(kind, kind)})."
                chosen.append((candidate.id, f"{reason} First score: {candidate.first_score}."))
    taken = {i for i, _ in chosen}
    for candidate in [c for c in reversed(ranked) if c.id not in taken][:weak]:
        reason = "Weak first impression, chosen so that the check does not only cover firms that already look good."
        chosen.append((candidate.id, f"{reason} First score: {candidate.first_score}."))
    return chosen


_KINDS = {
    "solar_epc": "EPC companies",
    "solar_contractor": "contractors",
    "installation_agency": "installers",
    "maintenance_provider": "maintenance firms",
    "independent_business": "shops and dealers",
    "official_register": "from the official supplier list",
    "unknown": "type not stated",
}


def how_many(partners_wanted: int) -> int:
    """How many businesses to check for a goal."""
    limits = rules().selection
    return max(limits["least"], min(partners_wanted * limits["per_partner"], limits["most"]))


async def select_for_check(session: AsyncSession, run_id: UUID, target: int) -> list[UUID]:
    """Mark the businesses to check. A run that already chose keeps its choice."""
    links = {
        link.business_id: link
        for link in await session.scalars(select(RunBusiness).where(RunBusiness.research_run_id == run_id))
    }
    if earlier := [i for i, link in links.items() if link.selected_for_verification]:
        return earlier
    subjects = await load_subjects(session, run_id, links)
    clusters = duplicate_groups(links, await undecided_in_run(session, run_id))
    kinds = dict(
        (i, kind)
        for i, kind in await session.execute(
            select(Business.id, Business.business_type).where(Business.id.in_(list(links)))
        )
    )

    def kind(i: UUID) -> str:
        from_register = links[i].discovered_via == "official_register"
        return "official_register" if kinds[i] == "unknown" and from_register else kinds[i]

    chosen = choose(
        [
            Candidate(i, subjects[i].name, link.area_match, kind(i), assess(subjects[i]).trust_score, clusters[i])
            for i, link in links.items()
        ],
        most=how_many(target),
        weak=rules().selection["weak"],
    )
    for business_id, reason in chosen:
        links[business_id].selected_for_verification, links[business_id].selection_reason = True, reason
    await session.flush()
    return [i for i, _ in chosen]


_REGISTER_NAMED = re.compile(r"\bt[gs]redco\b|renewable energy development corp", re.I)
_RECORDED = {
    "business_identity": "its name",
    "solar_services": "its solar work",
    "geographic_presence": "where it works",
    "operational_activity": "recent work",
    "experience": "its experience",
}


def _still_counts(kind: str, value: str) -> bool:
    """A website may have been put on the ignore list after it was recorded."""
    return kind != "web_domain" or not is_ignored(f"https://{value}/")


async def load_firm(session: AsyncSession, run_id: UUID, business_id: UUID) -> Firm:
    """What the in-depth check has to know about a business before it starts."""
    business = await session.get_one(Business, business_id)
    merged = await session.scalars(
        select(Business.canonical_name).where(Business.merged_into_id == business_id).order_by(Business.created_at)
    )
    places = await session.scalars(
        select(BusinessLocation)
        .where(BusinessLocation.business_id == business_id)
        .order_by(BusinessLocation.is_primary.desc(), BusinessLocation.created_at, BusinessLocation.id)
    )
    identifiers = await session.execute(
        select(BusinessIdentifier.identifier_type, BusinessIdentifier.value).where(
            BusinessIdentifier.business_id == business_id
        )
    )
    locations = list(places)
    numbers = [(kind, value) for kind, value in identifiers if _still_counts(kind, value)]
    evidence = list(
        await session.scalars(
            select(BusinessEvidence)
            .where(BusinessEvidence.business_id == business_id, BusinessEvidence.research_run_id == run_id)
            .order_by(BusinessEvidence.created_at, BusinessEvidence.id)
        )
    )
    recorded: dict[UUID, list[str]] = {}
    for e in evidence:
        # A vague statement about solar work leaves room for a clearer one.
        clear = e.claim_type != "solar_services" or states_installation(e.evidence_excerpt)
        what = _RECORDED.get(e.claim_type)
        if e.claim_grounding == "grounded" and clear and what:
            quotes = recorded.setdefault(e.source_document_id, [])
            if what not in quotes:
                quotes.append(what)
    return Firm(
        id=business_id,
        names=list(dict.fromkeys([business.canonical_name, *merged])),
        places=[(p.town or "", p.district or "", p.location_type) for p in locations],
        registrations=frozenset(v for kind, v in numbers if kind != "web_domain"),
        domains=frozenset(v for kind, v in numbers if kind == "web_domain"),
        address_keys=frozenset(p.address_key for p in locations if p.address_key),
        found_on=frozenset(e.source_document_id for e in evidence),
        officially_listed=any(e.source_authenticity == "official" for e in evidence),
        recorded=recorded,
    )


# --- Scoring ------------------------------------------------------------------


async def load_subjects(session: AsyncSession, run_id: UUID, ids: Iterable[UUID]) -> dict[UUID, Subject]:
    """What the rules need to know about each business. Only this run's evidence counts."""
    wanted = list(ids)
    names = {
        i: name
        for i, name in await session.execute(
            select(Business.id, Business.canonical_name).where(Business.id.in_(wanted))
        )
    }
    items: dict[UUID, list[Item]] = {i: [] for i in names}
    for row, source in await session.execute(
        select(BusinessEvidence, SourceDocument)
        .join(SourceDocument, SourceDocument.id == BusinessEvidence.source_document_id)
        .where(BusinessEvidence.research_run_id == run_id, BusinessEvidence.business_id.in_(wanted))
        .order_by(BusinessEvidence.created_at, BusinessEvidence.id)
    ):
        items[row.business_id].append(
            Item(
                id=row.id,
                claim_type=row.claim_type,
                value=row.claim_value,
                excerpt=row.evidence_excerpt,
                status=row.evidence_status,
                authenticity=row.source_authenticity,
                grounding=row.claim_grounding,
                freshness=row.information_freshness,
                dated=row.evidence_date,
                family=_origin(source),
                source_name=source.source_name,
            )
        )
    identifiers: dict[UUID, list[tuple[str, str, str]]] = {}
    for found in await session.scalars(select(BusinessIdentifier).where(BusinessIdentifier.business_id.in_(wanted))):
        if _still_counts(found.identifier_type, found.value):
            identifiers.setdefault(found.business_id, []).append((found.issuer, found.identifier_type, found.value))
    doubts = await _doubts(session, run_id, set(wanted))
    plan = await session.scalar(select(ResearchRun.search_plan).where(ResearchRun.id == run_id))
    categories = SearchPlan.model_validate(plan).goal.categories if plan else []
    return {
        i: Subject(
            name=name,
            items=items[i],
            identifiers=sorted(identifiers.get(i, [])),
            doubts=doubts.get(i, []),
            goal_categories=categories,
        )
        for i, name in names.items()
    }


def _origin(source: SourceDocument) -> str:
    """Who the information comes from. A site that repeats the official list adds nothing to it."""
    repeats = source.source_type in ("other", "directory") and _REGISTER_NAMED.search(source.content_text or "")
    return publisher_of(registers()[0].url).family if repeats else source.publisher_family


async def _doubts(session: AsyncSession, run_id: UUID, wanted: set[UUID]) -> dict[UUID, list[Doubt]]:
    pairs = await undecided_in_run(session, run_id)
    ids = {i for p in pairs for i in (p.business_a_id, p.business_b_id)}
    names = {
        i: name
        for i, name in await session.execute(
            select(Business.id, Business.canonical_name).where(Business.id.in_(list(ids)))
        )
    }
    doubts: dict[UUID, list[Doubt]] = {}
    for p in pairs:
        for own, other in ((p.business_a_id, p.business_b_id), (p.business_b_id, p.business_a_id)):
            if own in wanted:
                doubts.setdefault(own, []).append(Doubt(names[other], p.rule))
    return doubts


async def score(session: AsyncSession, run_id: UUID, ids: Sequence[UUID]) -> list[Assessment]:
    """Score businesses on this run's evidence and keep the result. Doing it again replaces the result."""
    assessments = []
    for business_id, subject in (await load_subjects(session, run_id, ids)).items():
        found = assess(subject)
        points = {line.dimension: line.points for line in found.trust}
        values: dict[str, Any] = {
            "scoring_version": rules().version,
            "identity_score": points["identity"],
            "industry_relevance_score": points["solar"],
            "geographic_relevance_score": points["location"],
            "source_recency_score": points["recency"],
            "corroboration_score": points["corroboration"],
            "operational_evidence_score": points["operations"],
            "evidence_trust_score": found.trust_score,
            "partnership_fit_score": found.fit_score,
            "trust_breakdown": to_jsonable_python([asdict(line) for line in found.trust]),
            "fit_breakdown": to_jsonable_python([asdict(line) for line in found.fit]),
            "verification_status": found.status,
            "status_reason": found.status_reason,
            "verification_summary": found.summary,
            "mismatches": to_jsonable_python([asdict(m) for m in found.mismatches]),
            "missing_evidence": found.missing,
            "recommendation": found.recommendation,
        }
        result_id = await session.scalar(
            insert(VerificationResult)
            .values(research_run_id=run_id, business_id=business_id, **values)
            .on_conflict_do_update(
                index_elements=[VerificationResult.research_run_id, VerificationResult.business_id],
                set_={**values, "verified_at": func.now()},
            )
            .returning(VerificationResult.id)
        )
        await session.execute(
            update(RunBusiness)
            .where(RunBusiness.research_run_id == run_id, RunBusiness.business_id == business_id)
            .values(verification_result_id=result_id)
        )
        await session.execute(
            update(Business)
            .where(Business.id == business_id)
            .values(
                evidence_trust_score=found.trust_score,
                partnership_fit_score=found.fit_score,
                verification_status=found.status,
                last_verified_at=func.now(),
            )
        )
        assessments.append(found)
    await _summarise(session, run_id)
    return assessments


async def rescore(session: AsyncSession, ids: Iterable[UUID]) -> None:
    """After records were joined or a doubt was settled. The newest run is scored last, so its scores stay."""
    for business_id in dict.fromkeys(ids):
        runs = await session.scalars(
            select(RunBusiness.research_run_id)
            .join(ResearchRun, ResearchRun.id == RunBusiness.research_run_id)
            .where(RunBusiness.business_id == business_id, RunBusiness.verification_result_id.is_not(None))
            .order_by(ResearchRun.created_at)
        )
        for run_id in list(runs):
            await score(session, run_id, [business_id])


async def _summarise(session: AsyncSession, run_id: UUID) -> None:
    statuses = Counter(
        await session.scalars(
            select(VerificationResult.verification_status).where(VerificationResult.research_run_id == run_id)
        )
    )
    run = await session.get_one(ResearchRun, run_id, with_for_update=True)
    run.total_businesses_verified = statuses.total()
    run.final_summary = {**(run.final_summary or {}), "verification": dict(statuses)}
    await session.flush()
