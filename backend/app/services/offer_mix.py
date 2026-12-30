"""Which offers each group gets. The model proposes, and code makes sure that the groups differ. No model here."""

from collections.abc import Collection, Sequence
from typing import get_args

from pydantic import BaseModel

from app.graph.contracts import GroupOffers, OfferPlan, OfferType, SegmentKey
from app.services.campaign_rules import Problem, campaign_rules


class OfferMix(BaseModel):
    # The first one is the main offer.
    offers: list[OfferType]
    # The model's reason. None if code had to change its choice, because the reason no longer fits then.
    reason: str | None


def settle(groups: Sequence[SegmentKey], plan: OfferPlan | None) -> dict[SegmentKey, OfferMix]:
    """One or two offers for each group, and another main offer for each as long as there are enough of them."""
    rules = campaign_rules()
    enabled: list[OfferType] = [kind for kind in get_args(OfferType) if rules.offers[kind].enabled]
    proposed: dict[SegmentKey, GroupOffers] = {}
    for proposal in plan.groups if plan else []:
        proposed.setdefault(proposal.group, proposal)

    main: dict[SegmentKey, OfferType] = {}
    for group in groups:
        if (p := proposed.get(group)) and p.main_offer in enabled and p.main_offer not in main.values():
            main[group] = p.main_offer
    # Choices that work come first, so that a replacement never takes the offer of another group.
    for group in groups:
        if group not in main:
            wanted = [proposed[group].second_offer] if group in proposed else []
            choices = [o for o in (*wanted, rules.segments[group].usual_offer, *enabled) if o in enabled]
            main[group] = next((o for o in choices if o not in main.values()), choices[0])

    mixes: dict[SegmentKey, OfferMix] = {}
    for group in groups:
        offers, choice = [main[group]], proposed.get(group)
        if choice and (second := choice.second_offer) in enabled and second not in offers:
            # The same two offers in the other order would be the same campaign again.
            if {main[group], second} not in [set(m.offers) for m in mixes.values()]:
                offers.append(second)
        kept = choice and offers == [o for o in (choice.main_offer, choice.second_offer) if o]
        mixes[group] = OfferMix(offers=offers, reason=choice.reason if choice and kept else None)
    return mixes


def check_mix(offered: Collection[str], planned: Sequence[OfferType]) -> list[Problem]:
    """The writer has to keep to the plan, or two groups could end up with the same offers."""
    if set(offered) == set(planned):
        return []
    names = " and ".join(campaign_rules().offer_name(o) for o in planned)
    return [Problem("offers_not_planned", f"The offers for this group must be exactly these: {names}.")]
