"""The registration page's texts, the points and the sample sizes, read from config/registration.yaml."""

from functools import lru_cache
from typing import Literal, get_args

import yaml
from pydantic import BaseModel, ConfigDict, field_validator

from app.config import CONFIG_DIR
from app.graph.contracts import Condition, OfferType

Service = Literal["installation", "maintenance", "solar_pumps", "solar_water_heaters", "batteries_and_inverters"]
PointReason = Literal["joined", "solar_experience", "multiple_services"]
Confidence = Literal["preliminary", "low", "moderate"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BothLanguages(_Strict):
    en: str
    te: str


class PrivacyNotice(_Strict):
    en: list[str]
    te: list[str]


class SampleSizes(_Strict):
    low: int
    moderate: int


class RegistrationRules(_Strict):
    consent_version: str
    consent: BothLanguages
    privacy: PrivacyNotice
    about: BothLanguages
    services: dict[Service, BothLanguages]
    points: dict[PointReason, int]
    offers_te: dict[str, str]
    conditions_te: dict[Condition, str]
    sample_sizes: SampleSizes

    @field_validator("offers_te")
    @classmethod
    def _every_offer(cls, names: dict[str, str]) -> dict[str, str]:
        if set(names) != set(get_args(OfferType)):
            raise ValueError("every offer needs a Telugu name")
        return names

    @field_validator("points")
    @classmethod
    def _within_the_table(cls, points: dict[PointReason, int]) -> dict[PointReason, int]:
        if any(not 0 <= p <= 100 for p in points.values()):
            raise ValueError("points must be between 0 and 100")
        return points

    def points_for(self, *, solar_experience: bool, services: int) -> dict[PointReason, int]:
        """What a registration earns. The only place where points come from."""
        earned = {
            "joined": True,
            "solar_experience": solar_experience,
            "multiple_services": services >= 2,
        }
        return {reason: points for reason, points in self.points.items() if earned[reason]}

    def confidence(self, testers: int) -> Confidence:
        """How far an observation from this many testers can be trusted. Never the model's opinion."""
        if testers < self.sample_sizes.low:
            return "preliminary"
        return "low" if testers < self.sample_sizes.moderate else "moderate"


@lru_cache
def registration_rules() -> RegistrationRules:
    return RegistrationRules.model_validate(yaml.safe_load((CONFIG_DIR / "registration.yaml").read_text()))
