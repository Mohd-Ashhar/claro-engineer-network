"""Draw the cases that people assess, and write the report from their answers.

    python -m scripts.evaluation sample RUN_ID
    python -m scripts.evaluation report RUN_ID [--write]

The assessing itself is done in the app, under Evaluations. The report is refused until every case has been assessed.
"""

import argparse
import asyncio
import sys
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from app.db import get_engine, transaction
from app.errors import AppError
from app.schemas.evaluations import EvaluationReport, Measure
from app.services import evaluation

REPORT = Path(__file__).resolve().parents[2] / "docs" / "EVAL_REPORT.md"

CATEGORIES = {
    "extraction": "Reading businesses from websites",
    "deduplication": "Recognising duplicates",
    "verification": "Checking the evidence",
    "trust_scoring": "Trust scores",
    "campaign_quality": "Campaign texts",
}
MEASURES = {
    "field_precision": "fields read correctly",
    "fields_missed": "fields left out",
    "precision": "precision",
    "recall": "recall",
    "f1": "F1",
    "wrong_merges": "wrong merges",
    "missed_duplicates": "duplicates missed",
    "agreement": "agreement with the reviewer",
    "mean_score_difference": "average score difference",
    "status_agreement": "same status",
    "trusted_wrongly": "trusted without good reason",
    "quality": "average rating",
}


def measure(m: Measure) -> str:
    if m.value is None:
        return "cannot be measured with these cases"
    number = f"{m.value.normalize():f}"
    return {"percent": f"{number}%", "count": number, "points": f"{number} points", "rating": f"{number} of 5"}[m.unit]


def dollars(cost: Decimal | None) -> str:
    return "not available" if cost is None else f"${cost:.4f}"


def markdown(r: EvaluationReport) -> str:
    """One page. Every figure comes from the report, which comes from the answers of people."""

    def accuracy(value: int | None) -> str:
        return "–" if value is None else f"{value}%"

    rows = [
        f"| {CATEGORIES[c.category]} | {c.cases} | {c.correct} | {c.incorrect} | {accuracy(c.accuracy)} | "
        + "; ".join(f"{MEASURES[m.key]}: {measure(m)}" for m in c.measures if m.key in MEASURES)
        + " |"
        for c in r.categories
    ]
    people = "One person" if r.evaluators == 1 else f"{r.evaluators} people"
    left_out = f" {r.not_judged} could not be judged." if r.not_judged else ""
    return "\n".join(
        [
            "# AI evaluation report",
            "",
            f"**Goal of the research:** {r.goal}  ",
            f"**Cases drawn:** {r.drawn_at:%d %B %Y}. **Assessed by {r.finished_at:%d %B %Y}.**",
            "",
            f"## Result: {r.correct} of {r.correct + r.incorrect} judged cases correct ({accuracy(r.accuracy)})",
            "",
            f"{people} checked {r.cases} cases by hand.{left_out}",
            "",
            "| What the AI did | Cases | Correct | Incorrect | Accuracy | Details |",
            "|---|---|---|---|---|---|",
            *rows,
            "",
            "## Method",
            "",
            "- A script drew the cases at random with a fixed seed. Nobody picked them.",
            "- Each case shows what the AI produced and the public sources it used. The reviewer opened the sources.",
            "- For duplicates and trust scores the reviewer answered before seeing the AI's result.",
            "- A business read from a website is correct only if no field is wrong or missing.",
            "- A trust score is correct if the reviewer arrives at the same status.",
            "- A campaign text is correct if it is rated 4 of 5 on average and never below 3.",
            "",
            "## Worst mistake",
            "",
            r.worst_mistake,
            "",
            f"**What we do about it:** {r.corrective_action}",
            "",
            "## Cost",
            "",
            f"- **For each verified lead:** {dollars(r.cost_per_verified_lead)} for AI and web search together"
            f" ({r.businesses_verified} businesses)",
            f"- **For each verified or partially verified lead:** {dollars(r.cost_per_usable_lead)}"
            f" ({r.businesses_usable} businesses)",
            f"- **For each business checked in depth:** {dollars(r.ai_cost_per_checked_business)} for the AI and"
            f" {dollars(r.search_cost_per_checked_business)} for web search ({r.businesses_checked} businesses)",
            f"- **This research run:** {dollars(r.ai_cost)} for the AI and {dollars(r.search_cost)} for web search",
            f"- **All runs together:** {dollars(r.total_ai_cost)} for the AI",
            "",
            "## Kept away from the AI on purpose",
            "",
            "Approving a campaign. It spends money and speaks for Claro, so only a person with the reviewer role can"
            " do it, and the database refuses every other way.",
            "",
            "## Limitations",
            "",
            *(f"- {text}" for text in r.limitations),
            "",
        ]
    )


async def run(action: str, run_id: UUID, write: bool) -> None:
    async with transaction() as session:
        if action == "sample":
            print(f"{await evaluation.draw(session, run_id)} cases drawn. Assess them in the app, under Evaluations.")
            return
        text = markdown(await evaluation.report(session, run_id))
    if write:
        REPORT.write_text(text)
        print(f"written: {REPORT}")
    else:
        print(text)


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("sample", "report"))
    parser.add_argument("run_id", type=UUID)
    parser.add_argument("--write", action="store_true", help="save the report as docs/EVAL_REPORT.md")
    args = parser.parse_args()
    try:
        await run(args.action, args.run_id, args.write)
    except AppError as exc:
        print(exc.message)
        return 1
    finally:
        await get_engine().dispose()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
