"""Step 12: the model proposes which offers suit which group. Code makes sure that no two groups get the same."""

import json
from collections import Counter
from typing import Any, cast

from app.db import transaction
from app.graph.contracts import OfferPlan, SegmentKey
from app.graph.runtime import Step
from app.graph.state import AcquisitionState
from app.llm.base import LLMError
from app.services import segmentation
from app.services.campaign_rules import campaign_rules
from app.services.offer_mix import settle


async def offer_planning(state: AcquisitionState, step: Step) -> dict[str, Any]:
    async with transaction() as session:
        groups = await segmentation.groups_of(session, step.run_id)
        facts = [{"group": g.segment_key, **await segmentation.describe(session, step.run_id, g)} for g in groups]
    if not groups:
        step.summary = {"groups": 0}
        return {"offer_plan": {}}
    offers = {
        kind: {"what": offer.what, "suits": offer.suits, "paid_in_cash": offer.cash}
        for kind, offer in campaign_rules().offers.items()
        if offer.enabled
    }
    request = json.dumps({"groups": facts, "offers": offers}, ensure_ascii=False, indent=1)
    counts: Counter[str] = Counter()
    try:
        plan = await step.ask_model(
            task="campaign",
            prompt_name="offer_planner",
            prompt=f"Choose the offers for:\n{request}",
            schema=OfferPlan,
            effort="medium",
        )
    except LLMError:
        # The usual offer of each group is good enough to go on with, and a person can change it.
        plan, counts["model_failed"] = None, 1
    mixes = settle([cast(SegmentKey, g.segment_key) for g in groups], plan)
    counts["changed_by_code"] = sum(mix.reason is None for mix in mixes.values())
    step.summary = {"groups": len(groups), **counts, **{key: _names(mix.offers) for key, mix in mixes.items()}}
    # Kept with the run, so that continuing after a failure does not plan again.
    return {"offer_plan": {key: mix.model_dump() for key, mix in mixes.items()}}


def _names(offers: list[Any]) -> str:
    return " and ".join(campaign_rules().offer_name(o) for o in offers)
