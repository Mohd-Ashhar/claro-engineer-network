"""What campaigns may offer and say, read from config/campaigns.yaml."""

from dataclasses import dataclass
from functools import lru_cache

import yaml
from pydantic import BaseModel

from app.config import CONFIG_DIR
from app.graph.contracts import Condition, Language, OfferType, SegmentKey


@dataclass(frozen=True)
class Problem:
    """Something a campaign must not go out with. The message is shown to the operator."""

    code: str
    message: str


class OfferRule(BaseModel):
    name: str
    enabled: bool
    # Only cash is a fixed amount for the partner. Other costs are internal estimates.
    cash: bool
    what: str
    # Whom it is likely to move. An assumption, for the model's choice.
    suits: str
    # Lowest and highest usual cost for one engineer, in rupees.
    usual_cost: tuple[int, int]


class SegmentRule(BaseModel):
    name: str
    # The band of the "solar_services" line of the fit score.
    solar_work: str
    usual_offer: OfferType
    description: str


class Audience(BaseModel):
    statuses: list[str]
    # Bands of the "coverage" line of the fit score.
    coverage: list[str]


class CampaignRules(BaseModel):
    version: str
    sender: str
    # One entry for each OfferType.
    offers: dict[str, OfferRule]
    conditions: dict[Condition, str]
    audience: Audience
    segments: dict[SegmentKey, SegmentRule]
    misspelt_names: dict[str, str]
    standard_note: dict[Language, str]
    opt_out: dict[Language, str]

    def offer_name(self, offer_type: str) -> str:
        return self.offers[offer_type].name if offer_type in self.offers else offer_type


@lru_cache
def campaign_rules() -> CampaignRules:
    return CampaignRules.model_validate(yaml.safe_load((CONFIG_DIR / "campaigns.yaml").read_text()))
