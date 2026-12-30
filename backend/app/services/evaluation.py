"""Draws the cases in which people check the AI's work, keeps their answers and builds the report.

No model takes part, and nothing here answers for a person.
"""

import random
from collections.abc import Hashable, Iterable, Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from itertools import combinations
from typing import Any, cast
from uuid import UUID, uuid4

from pydantic import TypeAdapter
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.errors import AppError, not_found, require_no_contact_details
from app.graph.contracts import Language
from app.models import (
    AcquisitionGoal,
    AiEvaluation,
    Business,
    BusinessEvidence,
    BusinessSegment,
    Campaign,
    CampaignMessage,
    CampaignOffer,
    DuplicateCandidate,
    EvaluationConclusion,
    ResearchRun,
    RunBusiness,
    SegmentMember,
    SourceDocument,
    User,
    VerificationResult,
)
from app.schemas import evaluations as schemas
from app.services.businesses import profiles, undecided_in_run
from app.services.campaign_rules import campaign_rules
from app.services.entity_resolution import compare
from app.services.evaluation_rules import (
    BLIND,
    CATEGORIES,
    AssessedCase,
    category_result,
    evaluation_rules,
    judge,
    percent,
)
from app.services.scoring import rules as scoring_rules

# Pairs kept apart are drawn from the most similar ones: nobody learns from two names that share nothing.
_NEAR_MISSES = 10
_ANSWERS: TypeAdapter[schemas.Answers] = TypeAdapter(schemas.Answers)

Case = tuple[str, UUID | None, schemas.AiOutput]


# --- Drawing the cases ------------------------------------------------------------------


async def draw(session: AsyncSession, run_id: UUID) -> int:
    """Draw the cases of a run once. Returns how many there are."""
    run = await session.get(ResearchRun, run_id, with_for_update=True)
    if run is None:
        raise not_found("Research run")
    if run.purged_at is not None:
        raise AppError(409, "data_deleted", "The data of this research has already been deleted.")
    if run.status != "completed" and not (run.status == "paused" and run.current_node == "human_approval"):
        raise AppError(409, "not_finished", "Cases can be drawn once the research has finished.")
    if await session.scalar(select(AiEvaluation.id).where(AiEvaluation.research_run_id == run_id).limit(1)):
        raise AppError(409, "already_drawn", "The cases of this research have already been drawn.")
    chance, wanted = random.Random(evaluation_rules().seed), evaluation_rules().cases  # noqa: S311
    # Different businesses: a person who has seen what the AI says about one cannot score it blind.
    scores, evidence = wanted["trust_scoring"], wanted["verification"]
    checked = spread(chance, await _by_status(session, run_id), scores + evidence)
    blind, open_ = checked[::2][:scores], checked[1::2][:evidence]
    drawn: dict[schemas.Category, list[Case]] = {
        "extraction": await _extraction(session, run_id, chance, wanted["extraction"]),
        "deduplication": await _pairs(session, run_id, chance, wanted["deduplication"]),
        "verification": await _checked(session, run_id, open_, blind=False),
        "trust_scoring": await _checked(session, run_id, blind, blind=True),
        "campaign_quality": await _campaigns(session, run_id, chance, wanted["campaign_quality"]),
    }
    session.add_all(
        AiEvaluation(
            id=uuid4(),
            research_run_id=run_id,
            business_id=business_id,
            evaluation_category=category,
            case_key=key,
            ai_output=output.model_dump(mode="json"),
        )
        for category, cases in drawn.items()
        for key, business_id, output in cases
    )
    await session.flush()
    return sum(map(len, drawn.values()))


def spread[T: Hashable](chance: random.Random, groups: Mapping[str, Sequence[T]], wanted: int) -> list[T]:
    """Draw from each group in turn, so that a rare result is checked as well as a common one."""
    waiting = {name: chance.sample(list(groups[name]), len(groups[name])) for name in sorted(groups)}
    chosen: list[T] = []
    while len(chosen) < wanted and any(waiting.values()):
        for items in waiting.values():
            if items and len(chosen) < wanted:
                chosen.append(items.pop())
    return chosen


async def _extraction(session: AsyncSession, run_id: UUID, chance: random.Random, wanted: int) -> list[Case]:
    """Businesses as the model read them on one site. Register rows are read by code, so they are not cases."""
    other = aliased(Business)
    pool = list(
        await session.scalars(
            select(Business.id)
            .where(
                ~Business.extraction_key.startswith("register:"),
                Business.id.in_(
                    select(BusinessEvidence.original_business_id).where(BusinessEvidence.research_run_id == run_id)
                ),
                # A joined record also holds what other sites said.
                ~select(other.id).where(other.merged_into_id == Business.id).exists(),
            )
            .order_by(Business.id)
        )
    )
    chosen = chance.sample(pool, min(wanted, len(pool)))
    records = {b.id: b for b in await session.scalars(select(Business).where(Business.id.in_(chosen)))}
    evidence = await _evidence(session, run_id, chosen, by_original=True)
    cases: list[Case] = []
    for i in chosen:
        read = [(e, s) for e, s in evidence[i] if e.claim_value]
        services = [service for e, _ in read for service in e.claim_value.get("services", [])]
        places = [_place(e.claim_value) for e, _ in read if e.claim_type == "geographic_presence"]
        shown = schemas.ExtractionCase(
            name=records[i].canonical_name,
            places=list(dict.fromkeys(places)),
            services=list(dict.fromkeys(services)),
            website_url=records[i].website_url,
            quotes=[_quote(e, s) for e, s in read],
        )
        cases.append((str(i), i, schemas.AiOutput(shown=shown)))
    return cases


def _place(claim: Mapping[str, Any]) -> str:
    place = ", ".join(dict.fromkeys(str(claim[k]) for k in ("town", "district") if claim.get(k)))
    return f"{place} ({claim['relation']})" if claim.get("relation") else place


async def _pairs(session: AsyncSession, run_id: UUID, chance: random.Random, wanted: int) -> list[Case]:
    """Some pairs that were joined, some that a person was asked about and some look-alikes that were kept apart."""
    merged = await session.scalars(
        select(DuplicateCandidate)
        .where(DuplicateCandidate.research_run_id == run_id, DuplicateCandidate.decision == "auto_merged")
        .order_by(DuplicateCandidate.id)
    )
    flagged = sorted(await undecided_in_run(session, run_id), key=lambda c: c.id)
    found = select(RunBusiness.business_id).where(RunBusiness.research_run_id == run_id)
    own = await profiles(session, only=await session.scalars(found.order_by(RunBusiness.business_id)))
    apart = [
        (a.id, b.id, decision.rule, decision.similarity)
        for a, b in combinations(sorted(own, key=lambda p: p.id), 2)
        if (decision := compare(a, b)).action == "separate"
    ]
    nearest = sorted(apart, key=lambda p: (-p[3], p[0], p[1]))[:_NEAR_MISSES]
    groups: dict[str, list[tuple[UUID, UUID, str, float]]] = {
        "merged": [(c.business_a_id, c.business_b_id, c.rule, float(c.name_similarity)) for c in merged],
        "flagged": [(c.business_a_id, c.business_b_id, c.rule, float(c.name_similarity)) for c in flagged],
        "kept_apart": nearest,
    }
    named = {name: [(name, *pair) for pair in pairs] for name, pairs in groups.items()}
    chosen = spread(chance, named, wanted)
    ids = [i for _, a, b, *_ in chosen for i in (a, b)]
    records = {b.id: b for b in await session.scalars(select(Business).where(Business.id.in_(ids)))}
    evidence = await _evidence(session, run_id, ids, by_original=True)

    def record(i: UUID) -> schemas.Record:
        b = records[i]
        return schemas.Record(
            name=b.canonical_name,
            town=b.city,
            district=b.district,
            website_url=b.website_url,
            quotes=[_quote(e, s) for e, s in evidence[i]],
        )

    return [
        (
            f"{a}|{b}",
            None,
            schemas.AiOutput(
                shown=schemas.DuplicateCase(left=record(a), right=record(b)),
                withheld=schemas.DuplicateAnswer(
                    decision=cast(schemas.PairDecision, name), rule=rule, name_similarity=Decimal(str(similarity))
                ),
            ),
        )
        for name, a, b, rule, similarity in chosen
    ]


async def _by_status(session: AsyncSession, run_id: UUID) -> dict[str, list[UUID]]:
    groups: dict[str, list[UUID]] = {}
    for status, business_id in await session.execute(
        select(VerificationResult.verification_status, VerificationResult.business_id)
        .where(VerificationResult.research_run_id == run_id)
        .order_by(VerificationResult.business_id)
    ):
        groups.setdefault(status, []).append(business_id)
    return groups


async def _checked(session: AsyncSession, run_id: UUID, chosen: Sequence[UUID], *, blind: bool) -> list[Case]:
    """Businesses with the evidence that their check rests on. A blind case withholds the score."""
    results = {
        r.business_id: (r, name)
        for r, name in await session.execute(
            select(VerificationResult, Business.canonical_name)
            .join(Business, Business.id == VerificationResult.business_id)
            .where(VerificationResult.research_run_id == run_id, VerificationResult.business_id.in_(chosen))
        )
    }
    evidence = await _evidence(session, run_id, chosen)
    cases: list[Case] = []
    for i in chosen:
        result, name = results[i]
        quotes = [
            schemas.JudgedQuote(
                **_quote(e, s).model_dump(),
                authenticity=e.source_authenticity,
                grounding=e.claim_grounding,
                freshness=e.information_freshness,
                evidence_date=e.evidence_date,
                supports=e.evidence_status == "supports",
            )
            for e, s in evidence[i]
        ]
        mismatches = [str(m["description"]) for m in result.mismatches]
        if blind:
            answer = schemas.TrustAnswer(
                score=int(result.evidence_trust_score),
                status=cast(Any, result.verification_status),
                status_reason=result.status_reason,
                breakdown=cast(Any, result.trust_breakdown),
            )
            trust = schemas.TrustCase(name=name, quotes=quotes, mismatches=mismatches)
            output = schemas.AiOutput(shown=trust, withheld=answer)
        else:
            output = schemas.AiOutput(
                shown=schemas.VerificationCase(
                    name=name,
                    quotes=quotes,
                    summary=result.verification_summary,
                    mismatches=mismatches,
                    missing_evidence=[str(m) for m in result.missing_evidence],
                )
            )
        cases.append((str(i), i, output))
    return cases


async def _campaigns(session: AsyncSession, run_id: UUID, chance: random.Random, wanted: int) -> list[Case]:
    """One case is one campaign in one language, because a good English text can come with a poor Telugu one."""
    members = (
        select(func.count())
        .select_from(SegmentMember)
        .where(SegmentMember.segment_id == BusinessSegment.id)
        .correlate(BusinessSegment)
        .scalar_subquery()
    )
    campaigns = {
        c.id: (c, segment, size)
        for c, segment, size in await session.execute(
            select(Campaign, BusinessSegment, members)
            .join(BusinessSegment, BusinessSegment.id == Campaign.segment_id)
            .where(Campaign.research_run_id == run_id)
        )
    }
    texts: dict[tuple[UUID, str], list[CampaignMessage]] = {}
    for m in await session.scalars(
        select(CampaignMessage)
        # What a person has rewritten is no longer the AI's work.
        .where(CampaignMessage.campaign_id.in_(campaigns), CampaignMessage.generated_by_ai)
        .order_by(CampaignMessage.message_type)
    ):
        texts.setdefault((m.campaign_id, m.language), []).append(m)
    offers = await session.scalars(
        select(CampaignOffer).where(CampaignOffer.campaign_id.in_(campaigns)).order_by(CampaignOffer.offer_type)
    )
    offered: dict[UUID, list[schemas.OfferedTerms]] = {}
    for o in offers:
        offered.setdefault(o.campaign_id, []).append(
            schemas.OfferedTerms(
                name=campaign_rules().offer_name(o.offer_type),
                description=o.offer_description,
                reward_per_engineer=o.reward_per_engineer,
                target_participants=o.target_participants,
                conditions=o.eligibility_conditions,
            )
        )
    pool = sorted(texts, key=lambda k: (str(k[0]), k[1]))
    cases: list[Case] = []
    for campaign_id, language in chance.sample(pool, min(wanted, len(pool))):
        campaign, segment, size = campaigns[campaign_id]
        shown = schemas.CampaignCase(
            campaign_name=campaign.campaign_name,
            segment_name=segment.segment_name,
            segment_description=segment.segment_description,
            audience_size=size,
            language=cast(Language, language),
            texts=[schemas.CampaignText.model_validate(m) for m in texts[campaign_id, language]],
            offers=offered.get(campaign_id, []),
        )
        cases.append((f"{campaign_id}|{language}", None, schemas.AiOutput(shown=shown)))
    return cases


async def _evidence(
    session: AsyncSession, run_id: UUID, ids: Iterable[UUID], *, by_original: bool = False
) -> dict[UUID, list[tuple[BusinessEvidence, SourceDocument]]]:
    """The run's quotes by business, or by the record they were first found for."""
    owner = BusinessEvidence.original_business_id if by_original else BusinessEvidence.business_id
    found: dict[UUID, list[tuple[BusinessEvidence, SourceDocument]]] = {i: [] for i in ids}
    rows = await session.execute(
        select(owner, BusinessEvidence, SourceDocument)
        .join(SourceDocument, SourceDocument.id == BusinessEvidence.source_document_id)
        .where(BusinessEvidence.research_run_id == run_id, owner.in_(found))
        .order_by(BusinessEvidence.claim_type, BusinessEvidence.created_at, BusinessEvidence.id)
    )
    for i, evidence, source in rows:
        found[i].append((evidence, source))
    return found


def _quote(evidence: BusinessEvidence, source: SourceDocument) -> schemas.Quote:
    return schemas.Quote(
        claim=evidence.claim_type,
        excerpt=evidence.evidence_excerpt,
        source_name=source.source_name,
        source_url=evidence.source_url,
        access_mode=source.access_mode,
    )


# --- Answers -----------------------------------------------------------------------------


async def assess(session: AsyncSession, run_id: UUID, case_id: UUID, user_id: UUID, body: schemas.Assess) -> None:
    case = await session.scalar(
        select(AiEvaluation).where(AiEvaluation.id == case_id, AiEvaluation.research_run_id == run_id).with_for_update()
    )
    if case is None:
        raise not_found("Case")
    if not case.ai_output:
        raise AppError(409, "data_deleted", "The data of this research has already been deleted.")
    if _is_final(case):
        raise AppError(409, "answer_final", "The AI's answer was shown after this one, so it cannot be changed.")
    require_no_contact_details(body.notes)
    judgment = judge(schemas.AiOutput.model_validate(case.ai_output), body.answers) if body.answers else None
    case.human_assessment = body.answers.model_dump(mode="json") if body.answers else {"cannot_be_judged": True}
    case.passed = judgment.passed if judgment else None
    case.outcome = judgment.outcome if judgment else None
    case.evaluator_id, case.evaluator_notes = user_id, body.notes
    case.assessed_at = await session.scalar(select(func.now()))
    await session.flush()


def _is_final(case: AiEvaluation) -> bool:
    return case.evaluation_category in BLIND and case.outcome is not None


async def conclude(session: AsyncSession, run_id: UUID, user_id: UUID, body: schemas.ConclusionInput) -> None:
    """The person who knows the mistakes says which one was the worst and what to do about it."""
    await _cases(session, run_id)
    require_no_contact_details(body.worst_mistake, body.corrective_action)
    values = {**body.model_dump(), "written_by": user_id}
    await session.execute(
        insert(EvaluationConclusion)
        .values(research_run_id=run_id, **values)
        .on_conflict_do_update(index_elements=[EvaluationConclusion.research_run_id], set_=values)
    )


# --- Reading -----------------------------------------------------------------------------


async def list_samples(session: AsyncSession) -> list[schemas.SampleListItem]:
    drawn_at = func.min(AiEvaluation.created_at)
    rows = await session.execute(
        select(
            AiEvaluation.research_run_id,
            AcquisitionGoal.original_goal,
            func.count(),
            func.count(AiEvaluation.assessed_at),
            drawn_at,
        )
        .join(ResearchRun, ResearchRun.id == AiEvaluation.research_run_id)
        .join(AcquisitionGoal, AcquisitionGoal.id == ResearchRun.goal_id)
        .group_by(AiEvaluation.research_run_id, AcquisitionGoal.original_goal)
        .order_by(drawn_at.desc())
    )
    return [
        schemas.SampleListItem(run_id=run_id, goal=goal, cases=cases, assessed=assessed, drawn_at=at)
        for run_id, goal, cases, assessed, at in rows
    ]


async def _cases(session: AsyncSession, run_id: UUID) -> list[AiEvaluation]:
    cases = list(await session.scalars(select(AiEvaluation).where(AiEvaluation.research_run_id == run_id)))
    if not cases:
        raise not_found("Evaluation")
    return sorted(cases, key=lambda c: (CATEGORIES.index(cast(schemas.Category, c.evaluation_category)), c.case_key))


async def _run_and_goal(session: AsyncSession, run_id: UUID) -> tuple[ResearchRun, str]:
    row = await session.execute(
        select(ResearchRun, AcquisitionGoal.original_goal)
        .join(AcquisitionGoal, AcquisitionGoal.id == ResearchRun.goal_id)
        .where(ResearchRun.id == run_id)
    )
    run, goal = row.one()
    return run, goal


async def detail(session: AsyncSession, run_id: UUID) -> schemas.EvaluationDetail:
    cases = await _cases(session, run_id)
    run, goal = await _run_and_goal(session, run_id)
    evaluators = select(AiEvaluation.evaluator_id).where(AiEvaluation.research_run_id == run_id)
    names = {
        user.id: user.full_name or user.email
        for user in await session.scalars(select(User).where(User.id.in_(evaluators)))
    }
    conclusion = await session.get(EvaluationConclusion, run_id)
    limits = scoring_rules().status
    return schemas.EvaluationDetail(
        run_id=run_id,
        goal=goal,
        drawn_at=min(c.created_at for c in cases),
        data_deleted_at=run.purged_at,
        cases=[_case(c, names) for c in cases],
        trust_guide=schemas.TrustGuide(
            lines=[
                schemas.GuideLine(
                    dimension=dimension,
                    bands=[
                        schemas.Band(points=points, meaning=evaluation_rules().trust_guide[dimension][band])
                        for band, points in bands.items()
                    ],
                )
                for dimension, bands in scoring_rules().trust.items()
            ],
            verified_from=limits["verified"],
            partially_verified_from=limits["partially_verified"],
        ),
        conclusion=schemas.Conclusion.model_validate(conclusion) if conclusion else None,
    )


def _case(case: AiEvaluation, names: Mapping[UUID, str]) -> schemas.EvaluationCase:
    output = schemas.AiOutput.model_validate(case.ai_output) if case.ai_output else None
    result = None
    if case.assessed_at is not None and case.evaluator_id is not None:
        result = schemas.CaseResult(
            answers=_ANSWERS.validate_python(case.human_assessment) if case.outcome is not None else None,
            passed=case.passed,
            notes=case.evaluator_notes,
            assessed_by=names[case.evaluator_id],
            assessed_at=case.assessed_at,
        )
    return schemas.EvaluationCase(
        id=case.id,
        category=cast(schemas.Category, case.evaluation_category),
        content=output.shown if output else None,
        withheld=output.withheld if output and case.outcome is not None else None,
        final=_is_final(case),
        result=result,
    )


# --- The report ------------------------------------------------------------------------------


async def report(session: AsyncSession, run_id: UUID) -> schemas.EvaluationReport:
    """Refused until a person has gone through every case: a partial report would look better or worse than it is."""
    cases = await _cases(session, run_id)
    if waiting := sum(c.assessed_at is None for c in cases):
        raise AppError(
            409, "review_incomplete", f"{waiting} of {len(cases)} cases have not been assessed yet.", {"open": waiting}
        )
    conclusion = await session.get(EvaluationConclusion, run_id)
    if conclusion is None:
        raise AppError(
            409, "conclusion_missing", "Describe the worst mistake and what to do about it first.", {"open": 0}
        )
    run, goal = await _run_and_goal(session, run_id)
    assessed = [AssessedCase(c.evaluation_category, c.passed, c.outcome) for c in cases]
    correct, incorrect = (sum(c.passed is wanted for c in assessed) for wanted in (True, False))
    checked = run.total_businesses_verified
    total_ai_cost = await session.scalar(select(func.sum(ResearchRun.estimated_ai_cost)))
    # Kept with the run, so these figures outlive the deletion of its data.
    statuses = (run.final_summary or {}).get("verification", {})
    verified = statuses.get("verified", 0)
    usable = verified + statuses.get("partially_verified", 0)

    def each(cost: Decimal, count: int) -> Decimal | None:
        return (cost / count).quantize(Decimal("0.0001")) if count else None

    return schemas.EvaluationReport(
        run_id=run_id,
        goal=goal,
        drawn_at=min(c.created_at for c in cases),
        finished_at=max(cast(datetime, c.assessed_at) for c in cases),
        evaluators=len({c.evaluator_id for c in cases}),
        cases=len(cases),
        correct=correct,
        incorrect=incorrect,
        not_judged=len(cases) - correct - incorrect,
        accuracy=percent(correct, correct + incorrect),
        categories=[category_result(category, assessed) for category in CATEGORIES],
        worst_mistake=conclusion.worst_mistake,
        corrective_action=conclusion.corrective_action,
        businesses_checked=checked,
        ai_cost=run.estimated_ai_cost,
        search_cost=run.estimated_search_cost,
        ai_cost_per_checked_business=each(run.estimated_ai_cost, checked),
        search_cost_per_checked_business=each(run.estimated_search_cost, checked),
        businesses_verified=verified,
        cost_per_verified_lead=each(run.estimated_ai_cost + run.estimated_search_cost, verified),
        businesses_usable=usable,
        cost_per_usable_lead=each(run.estimated_ai_cost + run.estimated_search_cost, usable),
        total_ai_cost=total_ai_cost or Decimal(0),
        limitations=_limitations(correct + incorrect, len(cases) - correct - incorrect),
    )


def _limitations(judged: int, not_judged: int) -> list[str]:
    enough = evaluation_rules().enough_cases
    found = [
        (True, "The sample is small and comes from one research run. The percentages are indications, not guarantees."),
        (judged < enough, f"Only {judged} cases could be judged. At least {enough} are needed."),
        (not_judged > 0, f"{not_judged} of the cases could not be judged. They count neither as correct nor as wrong."),
        (True, "Rare results were drawn on purpose, so the sample does not show how often each result occurs."),
        (True, "Extraction cases show whether what was read is right, not which businesses were overlooked."),
        (True, "Whether a business works well was not checked. Public sources do not show it."),
    ]
    return [text for applies, text in found if applies]
