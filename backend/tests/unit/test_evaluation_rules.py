"""What people's answers say about the AI, compared with figures worked out by hand."""

import random
from decimal import Decimal
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from app.errors import AppError
from app.schemas import evaluations as schemas
from app.services.evaluation import spread
from app.services.evaluation_rules import (
    CRITERIA,
    FIELDS,
    QUESTIONS,
    AssessedCase,
    EvaluationRules,
    category_result,
    evaluation_rules,
    judge,
)

ANSWERS: TypeAdapter[schemas.Answers] = TypeAdapter(schemas.Answers)


def answers(category: str, **values: Any) -> schemas.Answers:
    return ANSWERS.validate_python({"category": category, **values})


def extraction(**changes: Any) -> schemas.AiOutput:
    values: dict[str, Any] = {
        "name": "Zenith Pumps",
        "places": ["Warangal"],
        "services": ["solar_pumps"],
        "website_url": "https://zenithpumps.example",
        "quotes": [],
    }
    return schemas.AiOutput(shown=schemas.ExtractionCase(**{**values, **changes}))


def pair(decision: Any) -> schemas.AiOutput:
    record = schemas.Record(name="Zenith", town=None, district=None, website_url=None, quotes=[])
    return schemas.AiOutput(
        shown=schemas.DuplicateCase(left=record, right=record),
        withheld=schemas.DuplicateAnswer(decision=decision, rule="same_name_only", name_similarity=Decimal(95)),
    )


def scored(score: int, status: Any) -> schemas.AiOutput:
    return schemas.AiOutput(
        shown=schemas.TrustCase(name="Zenith", quotes=[], mismatches=[]),
        withheld=schemas.TrustAnswer(score=score, status=status, status_reason="", breakdown=[]),
    )


CHECKED = schemas.AiOutput(
    shown=schemas.VerificationCase(name="Zenith", quotes=[], summary=None, mismatches=[], missing_evidence=[])
)
CAMPAIGN = schemas.AiOutput(
    shown=schemas.CampaignCase(
        campaign_name="A",
        segment_name="B",
        segment_description="C",
        audience_size=1,
        language="te",
        texts=[],
        offers=[],
    )
)


def measures(category: Any, *cases: tuple[schemas.AiOutput, schemas.Answers]) -> dict[str, Any]:
    judged = [judge(output, given) for output, given in cases]
    result = category_result(category, [AssessedCase(category, j.passed, j.outcome) for j in judged])
    return {m.key: None if m.value is None else float(m.value) for m in result.measures}


def test_a_business_is_read_correctly_only_as_a_whole() -> None:
    right = dict.fromkeys(FIELDS, "correct")
    assert judge(extraction(), answers("extraction", **right)).passed is True
    assert judge(extraction(), answers("extraction", **{**right, "services": "wrong"})).passed is False
    empty = extraction(website_url=None)
    assert judge(empty, answers("extraction", **{**right, "website": "not_stated"})).passed is True
    assert judge(empty, answers("extraction", **{**right, "website": "missing"})).passed is False


@pytest.mark.parametrize(("site", "verdict"), [(None, "correct"), (None, "wrong"), ("https://a.example", "missing")])
def test_an_answer_must_fit_the_field(site: str | None, verdict: str) -> None:
    given = answers("extraction", **{**dict.fromkeys(FIELDS, "correct"), "website": verdict})
    with pytest.raises(AppError, match="website"):
        judge(extraction(website_url=site), given)


def test_field_precision() -> None:
    right = dict.fromkeys(FIELDS, "correct")
    found = measures(
        "extraction",
        (extraction(), answers("extraction", **{**right, "services": "wrong"})),
        (extraction(website_url=None), answers("extraction", **{**right, "website": "missing"})),
    )
    # 8 fields correct, 1 wrong, 1 left out.
    assert (found["field_precision"], found["services_precision"], found["fields_missed"]) == (89, 50, 1)
    assert found["website_precision"] == 100


def test_precision_and_recall_of_duplicates() -> None:
    def case(decision: str, same: bool) -> tuple[schemas.AiOutput, schemas.Answers]:
        return pair(decision), answers("deduplication", same_business=same)

    found = measures(
        "deduplication",
        case("merged", True),
        case("merged", False),
        case("flagged", True),
        case("flagged", False),
        case("kept_apart", False),
        case("kept_apart", True),
    )
    # Found and right: 2. Found but different: 2. Missed: 1.
    assert (found["precision"], found["recall"], found["f1"]) == (50, 67, 57)
    assert (found["wrong_merges"], found["needless_questions"], found["missed_duplicates"]) == (1, 1, 1)
    # Without a real duplicate among the cases, recall cannot be measured. It is not zero.
    none = measures("deduplication", case("kept_apart", False))
    assert (none["precision"], none["recall"], none["f1"]) == (None, None, None)


def test_agreement_leaves_out_questions_that_do_not_apply() -> None:
    first = {**dict.fromkeys(QUESTIONS, "yes"), "mismatches_right": "not_applicable"}
    second = {**dict.fromkeys(QUESTIONS, "yes"), "sources_independent": "no"}
    given = [answers("verification", **a) for a in (first, second)]
    assert [judge(CHECKED, a).passed for a in given] == [True, False]
    found = measures("verification", *((CHECKED, a) for a in given))
    assert (found["agreement"], found["sources_independent"], found["mismatches_right"]) == (86, 50, 100)
    nothing = judge(CHECKED, answers("verification", **dict.fromkeys(QUESTIONS, "not_applicable")))
    assert nothing.passed is None


def test_trust_scores_are_compared_with_the_persons_own() -> None:
    found = measures(
        "trust_scoring",
        (scored(80, "verified"), answers("trust_scoring", score=60, status="insufficient_evidence")),
        (scored(40, "insufficient_evidence"), answers("trust_scoring", score=45, status="insufficient_evidence")),
        (scored(60, "partially_verified"), answers("trust_scoring", score=80, status="verified")),
    )
    assert found == {"mean_score_difference": 15, "status_agreement": 33, "trusted_wrongly": 1}


@pytest.mark.parametrize(
    ("ratings", "passes"), [([4] * 6, True), ([5, 5, 5, 5, 5, 2], False), ([4, 4, 4, 4, 4, 3], False)]
)
def test_a_campaign_needs_a_good_average_and_no_weak_spot(ratings: list[int], passes: bool) -> None:
    given = answers("campaign_quality", **dict(zip(CRITERIA, ratings, strict=True)))
    assert judge(CAMPAIGN, given).passed is passes


def test_a_case_that_nobody_could_judge_counts_for_neither_side() -> None:
    cases = [
        AssessedCase("campaign_quality", None, None),
        AssessedCase("campaign_quality", True, dict.fromkeys(CRITERIA, 5)),
    ]
    result = category_result("campaign_quality", cases)
    assert (result.cases, result.correct, result.incorrect, result.not_judged, result.accuracy) == (2, 1, 0, 1, 100)
    empty = category_result("extraction", cases)
    assert (empty.cases, empty.accuracy) == (0, None)


def test_answers_and_cases_must_match() -> None:
    with pytest.raises(AppError, match="another kind"):
        judge(CAMPAIGN, answers("deduplication", same_business=True))
    with pytest.raises(ValidationError, match="Say why"):
        schemas.Assess(answers=None)
    with pytest.raises(ValidationError):
        answers("trust_scoring", score=101, status="verified")


def test_every_result_gets_its_turn_and_the_seed_decides() -> None:
    groups = {"common": list(range(20)), "rare": [100], "empty": []}
    first = spread(random.Random(1), groups, 5)
    assert 100 in first and len(set(first)) == 5
    assert first == spread(random.Random(1), dict(reversed(groups.items())), 5)
    assert len(spread(random.Random(1), {"few": [1, 2]}, 5)) == 2


def test_the_guide_follows_the_scoring_rules() -> None:
    rules = evaluation_rules()
    assert (sum(rules.cases.values()), rules.enough_cases) == (30, 25)
    guide = {**rules.trust_guide, "identity": {"official": "An official register lists it"}}
    with pytest.raises(ValidationError, match="no more and no less"):
        EvaluationRules.model_validate({**rules.model_dump(), "trust_guide": guide})
