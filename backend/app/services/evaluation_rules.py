"""What a person's answers say about the AI's work. Pure functions: every figure comes from stored answers."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from typing import Any, cast, get_args

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from app.config import CONFIG_DIR
from app.errors import AppError
from app.schemas import evaluations as schemas
from app.services.scoring import rules as scoring_rules

CATEGORIES: tuple[schemas.Category, ...] = get_args(schemas.Category)
# The AI's own answer is withheld in these, so an answer cannot be changed once it has been shown.
BLIND = ("deduplication", "trust_scoring")
FIELDS: tuple[schemas.ExtractedField, ...] = get_args(schemas.ExtractedField)
QUESTIONS = ("quotes_support_claims", "sources_independent", "mismatches_right", "uncertainty_right")
CRITERIA = ("fits_segment", "offers_suitable", "language_correct", "clear", "facts_correct", "claims_honest")
# A business with one of these can be invited by a campaign.
_TRUSTED = ("verified", "partially_verified")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CampaignPasses(_Strict):
    lowest: int
    average: Decimal


class EvaluationRules(_Strict):
    seed: int
    cases: dict[schemas.Category, int]
    enough_cases: int
    campaign_passes: CampaignPasses
    trust_guide: dict[str, dict[str, str]]

    @model_validator(mode="after")
    def _explains_every_band(self) -> "EvaluationRules":
        bands = {dimension: set(points) for dimension, points in scoring_rules().trust.items()}
        if {dimension: set(texts) for dimension, texts in self.trust_guide.items()} != bands:
            raise ValueError("the guide must explain the bands of scoring.yaml, no more and no less")
        return self


@lru_cache
def evaluation_rules() -> EvaluationRules:
    return EvaluationRules.model_validate(yaml.safe_load((CONFIG_DIR / "evaluation.yaml").read_text()))


# --- One case ------------------------------------------------------------------------


@dataclass(frozen=True)
class Judgment:
    # None if the answers say nothing for or against the AI.
    passed: bool | None
    # All that the report needs. Holds no business data, so it outlives the data of the run.
    outcome: dict[str, Any]


def judge(output: schemas.AiOutput, answers: schemas.Answers) -> Judgment:
    if answers.category != output.shown.category:
        raise AppError(422, "wrong_category", "These answers belong to another kind of case.")
    match answers:
        case schemas.ExtractionAnswers():
            return _extraction(cast(schemas.ExtractionCase, output.shown), answers)
        case schemas.DuplicateAnswers():
            decision = cast(schemas.DuplicateAnswer, output.withheld).decision
            found = decision != "kept_apart"
            return Judgment(found == answers.same_business, {"decision": decision, "same": answers.same_business})
        case schemas.VerificationAnswers():
            given = answers.model_dump(exclude={"category"})
            counts = Counter(given.values())
            return Judgment(None if counts["yes"] + counts["no"] == 0 else counts["no"] == 0, given)
        case schemas.TrustAnswers():
            ai = cast(schemas.TrustAnswer, output.withheld)
            return Judgment(
                ai.status == answers.status,
                {
                    "difference": abs(ai.score - answers.score),
                    "same_status": ai.status == answers.status,
                    "trusted_wrongly": ai.status in _TRUSTED and answers.status not in _TRUSTED,
                },
            )
        case schemas.CampaignAnswers():
            ratings: dict[str, int] = answers.model_dump(exclude={"category"})
            passes = evaluation_rules().campaign_passes
            average = Decimal(sum(ratings.values())) / len(ratings)
            return Judgment(min(ratings.values()) >= passes.lowest and average >= passes.average, ratings)


def _extraction(shown: schemas.ExtractionCase, answers: schemas.ExtractionAnswers) -> Judgment:
    verdicts: dict[str, str] = answers.model_dump(exclude={"category"})
    has_value = {
        "name": True,
        "places": bool(shown.places),
        "services": bool(shown.services),
        "website": bool(shown.website_url),
        "source": True,
    }
    for name, verdict in verdicts.items():
        if (verdict in ("correct", "wrong")) != has_value[name]:
            problem = "holds a value, so it is correct or wrong" if has_value[name] else "is empty"
            raise AppError(422, "answer_does_not_fit", f"The field “{name}” {problem}.")
    return Judgment(not {"wrong", "missing"} & set(verdicts.values()), verdicts)


# --- The report -----------------------------------------------------------------------


@dataclass(frozen=True)
class AssessedCase:
    category: str
    passed: bool | None
    # None if the person could not judge the case.
    outcome: dict[str, Any] | None


def percent(part: int, whole: int) -> int | None:
    return round(100 * part / whole) if whole else None


def category_result(category: schemas.Category, cases: Sequence[AssessedCase]) -> schemas.CategoryResult:
    own = [c for c in cases if c.category == category]
    results = Counter(c.passed for c in own)
    outcomes = [c.outcome for c in own if c.outcome is not None]
    return schemas.CategoryResult(
        category=category,
        cases=len(own),
        correct=results[True],
        incorrect=results[False],
        not_judged=results[None],
        accuracy=percent(results[True], results[True] + results[False]),
        measures=_MEASURES[category](outcomes),
    )


def _share(key: str, part: int, whole: int) -> schemas.Measure:
    value = percent(part, whole)
    return schemas.Measure(key=key, value=None if value is None else Decimal(value), unit="percent")


def _count(key: str, value: int) -> schemas.Measure:
    return schemas.Measure(key=key, value=Decimal(value), unit="count")


def _mean(key: str, values: Sequence[int], unit: Any) -> schemas.Measure:
    if not values:
        return schemas.Measure(key=key, value=None, unit=unit)
    mean = (Decimal(sum(values)) / len(values)).quantize(Decimal("0.1"), ROUND_HALF_UP)
    return schemas.Measure(key=key, value=mean, unit=unit)


def _of_extraction(outcomes: Sequence[dict[str, Any]]) -> list[schemas.Measure]:
    verdicts = {name: Counter(o[name] for o in outcomes) for name in FIELDS}
    everything = sum(verdicts.values(), Counter[str]())
    return [
        _share("field_precision", everything["correct"], everything["correct"] + everything["wrong"]),
        *(_share(f"{name}_precision", v["correct"], v["correct"] + v["wrong"]) for name, v in verdicts.items()),
        _count("fields_missed", everything["missing"]),
    ]


def _of_duplicates(outcomes: Sequence[dict[str, Any]]) -> list[schemas.Measure]:
    pairs = Counter((o["decision"] != "kept_apart", o["same"]) for o in outcomes)
    right, needless, missed = pairs[True, True], pairs[True, False], pairs[False, True]
    return [
        _share("precision", right, right + needless),
        _share("recall", right, right + missed),
        _share("f1", 2 * right, 2 * right + needless + missed),
        _count("wrong_merges", sum(o["decision"] == "merged" and not o["same"] for o in outcomes)),
        _count("needless_questions", sum(o["decision"] == "flagged" and not o["same"] for o in outcomes)),
        _count("missed_duplicates", missed),
    ]


def _of_verification(outcomes: Sequence[dict[str, Any]]) -> list[schemas.Measure]:
    answers = {q: Counter(o[q] for o in outcomes) for q in QUESTIONS}
    everything = sum(answers.values(), Counter[str]())
    return [
        _share("agreement", everything["yes"], everything["yes"] + everything["no"]),
        *(_share(q, a["yes"], a["yes"] + a["no"]) for q, a in answers.items()),
    ]


def _of_trust(outcomes: Sequence[dict[str, Any]]) -> list[schemas.Measure]:
    return [
        _mean("mean_score_difference", [o["difference"] for o in outcomes], "points"),
        _share("status_agreement", sum(o["same_status"] for o in outcomes), len(outcomes)),
        _count("trusted_wrongly", sum(o["trusted_wrongly"] for o in outcomes)),
    ]


def _of_campaigns(outcomes: Sequence[dict[str, Any]]) -> list[schemas.Measure]:
    return [
        _mean("quality", [o[c] for o in outcomes for c in CRITERIA], "rating"),
        *(_mean(c, [o[c] for o in outcomes], "rating") for c in CRITERIA),
    ]


_MEASURES = {
    "extraction": _of_extraction,
    "deduplication": _of_duplicates,
    "verification": _of_verification,
    "trust_scoring": _of_trust,
    "campaign_quality": _of_campaigns,
}
