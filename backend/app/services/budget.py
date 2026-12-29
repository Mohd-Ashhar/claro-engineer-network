"""Rules for offers. Pure functions, no model.

PostgreSQL enforces the same limits when offers are saved and when a campaign is approved.
These checks come first, so that people get a clear reason instead of a database error.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from app.services.campaign_rules import Problem, campaign_rules

MAX_REWARD_PER_ENGINEER = Decimal(1000)
MAX_PARTICIPANTS = 1000


@dataclass(frozen=True)
class Terms:
    """The figures of one offer."""

    offer_type: str
    reward: Decimal
    participants: int

    @property
    def total(self) -> Decimal:
        return self.reward * self.participants


def required_budget(offers: Sequence[Terms]) -> Decimal:
    return sum((o.total for o in offers), Decimal(0))


def combined_reward(offers: Sequence[Terms]) -> Decimal:
    """What one engineer can receive if every offer applies to them."""
    return sum((o.reward for o in offers), Decimal(0))


def check_offers(offers: Sequence[Terms], available: Decimal) -> list[Problem]:
    """Everything that is wrong with the offers of one campaign, given the budget it may use."""
    if not offers:
        return [Problem("offer_missing", "The campaign has no offer.")]
    problems = []
    rules = campaign_rules()
    for offer in offers:
        name = rules.offer_name(offer.offer_type)
        rule = rules.offers.get(offer.offer_type)
        if rule is None or not rule.enabled:
            problems.append(Problem("offer_not_allowed", f"{name} is not switched on as an offer."))
        if offer.reward <= 0:
            text = f"{name} needs a cost per engineer. Offers that are not paid in cash cost something too."
            problems.append(Problem("reward_missing", text))
        elif offer.reward > MAX_REWARD_PER_ENGINEER:
            text = f"{name} costs {rupees(offer.reward)} per engineer. The limit is {rupees(MAX_REWARD_PER_ENGINEER)}."
            problems.append(Problem("reward_limit_exceeded", text))
        if not 1 <= offer.participants <= MAX_PARTICIPANTS:
            text = f"{name} needs between 1 and {MAX_PARTICIPANTS:,} participants."
            problems.append(Problem("participants_invalid", text))
    for kind, times in Counter(o.offer_type for o in offers).items():
        if times > 1:
            text = f"{rules.offer_name(kind)} appears {times} times. Combine it into one offer."
            problems.append(Problem("offer_repeated", text))
    combined, required = combined_reward(offers), required_budget(offers)
    if len(offers) > 1 and combined > MAX_REWARD_PER_ENGINEER:
        text = (
            f"The offers cost {rupees(combined)} per engineer together. "
            f"The limit for one engineer is {rupees(MAX_REWARD_PER_ENGINEER)}."
        )
        problems.append(Problem("reward_limit_exceeded", text))
    if required > available:
        text = f"The offers need {rupees(required)}. Only {rupees(max(available, Decimal(0)))} is available."
        problems.append(Problem("budget_exceeded", text))
    return problems


def rupees(amount: Decimal) -> str:
    """₹1,00,000 in Indian grouping. Paise only when there are any."""
    whole, _, paise = f"{amount:.2f}".partition(".")
    sign, digits = ("-", whole[1:]) if whole.startswith("-") else ("", whole)
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return f"{sign}₹{','.join([*groups, tail])}{'' if paise == '00' else f'.{paise}'}"
