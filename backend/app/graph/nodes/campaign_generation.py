"""Step 13: the model writes a campaign for each group. Code checks it and asks once for a correction."""

import json
from collections import Counter
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.db import transaction
from app.graph.contracts import CampaignDraft, ConfirmedGoal
from app.graph.runtime import RunError, Step, in_parallel
from app.graph.state import AcquisitionState
from app.llm.base import LLMError
from app.models import BusinessSegment, Campaign
from app.services import campaigns, segmentation
from app.services.budget import MAX_REWARD_PER_ENGINEER
from app.services.campaign_rules import Problem, campaign_rules
from app.services.offer_mix import OfferMix, check_mix
from app.services.wording import LANGUAGE_NAMES, check_years


async def campaign_generation(state: AcquisitionState, step: Step) -> dict[str, Any]:
    goal = ConfirmedGoal.model_validate(state["parsed_goal"])
    plan = {key: OfferMix.model_validate(mix) for key, mix in state["offer_plan"].items()}
    async with transaction() as session:
        groups = await segmentation.groups_of(session, step.run_id)
        written = set(await session.scalars(select(Campaign.segment_id).where(Campaign.research_run_id == step.run_id)))
        facts = {g.id: await segmentation.describe(session, step.run_id, g) for g in groups}
        available = await campaigns.uncommitted_budget(session)
    # An equal share each, in whole rupees, so that the campaigns of a run fit into the budget together.
    share = available // len(groups) if groups else Decimal(0)
    outcomes: Counter[str] = Counter()

    async def write(group: BusinessSegment) -> LLMError | None:
        mix = plan[group.segment_key]
        request = _request(goal, facts[group.id], mix, share, len(groups))
        try:
            content, problems = await _best_draft(step, group, request, goal, mix, share, outcomes)
        except LLMError as exc:
            return exc
        async with transaction() as session:
            await campaigns.create(session, step.run_id, group.id, content, share, mix.offers)
        outcomes["written"] += 1
        outcomes["with_open_problems"] += bool(problems)
        return None

    # One failure does not stop the other campaigns. Continuing the run then writes only the missing ones.
    failures = [e for e in await in_parallel([g for g in groups if g.id not in written], write, 3) if e]
    step.summary = {"groups": len(groups), "budget_share": str(share), **outcomes}
    if failures:
        raise RunError(f"{len(failures)} of {len(groups)} campaigns could not be written. {failures[0].message}")
    return {}


def _request(goal: ConfirmedGoal, group: dict[str, Any], mix: OfferMix, share: Decimal, groups: int) -> dict[str, Any]:
    rules = campaign_rules()
    return {
        "about_claro": rules.sender,
        "group": group,
        "goal": {"partners_wanted": goal.target_count, "groups_addressed": groups},
        "languages": [LANGUAGE_NAMES[language] for language in goal.languages],
        # The main offer first.
        "offers": [
            {
                "offer_type": kind,
                "what": (offer := rules.offers[kind]).what,
                "suits": offer.suits,
                "paid_in_cash": offer.cash,
                "usual_cost_per_engineer": {"from": offer.usual_cost[0], "to": offer.usual_cost[1]},
            }
            for kind in mix.offers
        ],
        **({"why_these_offers_were_chosen": mix.reason} if mix.reason else {}),
        "conditions": rules.conditions,
        "limits_in_rupees": {
            "one_engineer_all_offers_together": int(MAX_REWARD_PER_ENGINEER),
            "budget_for_this_campaign": int(share),
        },
    }


async def _best_draft(
    step: Step,
    group: BusinessSegment,
    request: dict[str, Any],
    goal: ConfirmedGoal,
    mix: OfferMix,
    share: Decimal,
    outcomes: Counter[str],
) -> tuple[campaigns.Content, list[Problem]]:
    """The first draft, or a corrected one if code found fault with it and the correction is better."""
    facts = json.dumps(request, ensure_ascii=False, indent=1)

    async def ask(prompt: str, attempt: str) -> tuple[CampaignDraft, campaigns.Content, list[Problem]]:
        draft = await step.ask_model(
            task="campaign",
            prompt_name="campaign_writer",
            prompt=prompt,
            schema=CampaignDraft,
            effort="medium",
            about={"group": group.segment_key, "draft": attempt},
        )
        content = campaigns.from_draft(draft)
        others = check_mix([o.offer_type for o in content.offers], mix.offers)
        years = check_years(campaigns.all_texts(content), facts)
        return draft, content, [*others, *campaigns.check(content, goal.languages, share), *years]

    prompt = f"Write the campaign for:\n{facts}"
    draft, content, problems = await ask(prompt, "first")
    if not problems:
        return content, problems
    outcomes["sent_back"] += 1
    faults = "\n".join(f"- {p.message}" for p in problems)
    _, corrected, still_wrong = await ask(
        f"{prompt}\n\nThis is your first draft:\n{draft.model_dump_json(indent=1)}\n\n"
        f"It cannot be used because of these faults:\n{faults}\n\n"
        "Write the whole campaign again without them. Change nothing else.",
        "corrected",
    )
    return (corrected, still_wrong) if len(still_wrong) < len(problems) else (content, problems)
