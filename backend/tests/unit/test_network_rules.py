"""Points, sample sizes, the report's limitations and the limit on public calls."""

from collections import Counter
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from app.config import get_settings
from app.errors import AppError
from app.models import CampaignEvent
from app.schemas.runs import RunMetrics
from app.services import rate_limit
from app.services.analytics import respond, respond_by_offer
from app.services.registration_rules import registration_rules
from app.services.run_summary import limitations, trust_band


@pytest.mark.parametrize(
    ("solar", "services", "total"), [(True, 2, 100), (True, 1, 80), (False, 5, 70), (False, 0, 50)]
)
def test_points_follow_from_the_registration(solar: bool, services: int, total: int) -> None:
    assert sum(registration_rules().points_for(solar_experience=solar, services=services).values()) == total


@pytest.mark.parametrize(
    ("testers", "label"),
    [(1, "preliminary"), (9, "preliminary"), (10, "low"), (29, "low"), (30, "moderate"), (5000, "moderate")],
)
def test_small_samples_are_labelled(testers: int, label: str) -> None:
    assert registration_rules().confidence(testers) == label


def test_every_text_exists_in_both_languages() -> None:
    rules = registration_rules()
    assert len(rules.privacy.en) == len(rules.privacy.te)
    for texts in (rules.consent, rules.about, *rules.services.values()):
        assert texts.en.isascii() and any("\u0c00" <= c <= "\u0c7f" for c in texts.te)


def outcome(campaign: Any, tester: str, kind: str, offer: str | None = None) -> CampaignEvent:
    details = {"offer_type": offer} if offer else {}
    return CampaignEvent(campaign_id=campaign, tester_identifier=tester, event_type=kind, event_metadata=details)


def test_a_rate_needs_a_tester() -> None:
    nobody = respond([], registrations=7)
    assert (nobody.join_rate, nobody.confidence, nobody.registrations) == (None, None, 7)


def test_ten_tests_by_two_people_are_still_a_small_sample() -> None:
    events = [outcome(uuid4(), tester, "joined") for _ in range(5) for tester in ("T01", "T02")]
    response = respond(events, 0)
    assert (response.testers, response.tests, response.join_rate, response.confidence) == (2, 10, 100, "preliminary")


def test_an_offer_is_judged_by_the_campaigns_that_contain_it() -> None:
    a, b = uuid4(), uuid4()
    events = [outcome(a, "T01", "joined", "joining_kit"), outcome(a, "T02", "ignored"), outcome(b, "T01", "ignored")]
    found = {
        o.offer_type: o
        for o in respond_by_offer([(a, "joining_kit"), (a, "referral_bonus"), (b, "referral_bonus")], events)
    }
    kit, bonus = found["joining_kit"], found["referral_bonus"]
    assert (kit.campaigns, kit.tests, kit.join_rate, kit.named_most_important) == (1, 2, 50, 1)
    assert (bonus.campaigns, bonus.tests, bonus.join_rate, bonus.named_most_important) == (2, 3, 33, 0)


def figures(**changes: Any) -> RunMetrics:
    numbers = dict.fromkeys(RunMetrics.model_fields, 0)
    values: dict[str, Any] = {
        "businesses": 60,
        "businesses_at_least": 55,
        "businesses_target": 50,
        "businesses_verified": 60,
        "verification_statuses": {"verified": 20},
        "ai_cost": Decimal(0),
        "search_cost": Decimal(0),
    }
    return RunMetrics(**{**numbers, **values, **changes})


def test_a_report_names_its_limits() -> None:
    assert limitations(figures(), Counter(), wanted=20) == []
    found = limitations(
        figures(
            businesses=45,
            businesses_at_least=41,
            businesses_verified=40,
            verification_statuses={"verified": 5, "insufficient_evidence": 22},
            duplicates_undecided=4,
            sources=100,
            sources_failed=12,
        ),
        Counter(draft=1),
        wanted=20,
    )
    assert found == [
        "The search found at least 41 businesses. The target was 50.",
        "5 of the 20 partners asked for could be fully verified.",
        "There was too little evidence for 22 of 40 checked businesses.",
        "5 businesses were found but not checked in depth.",
        "4 pairs of records may be the same business. A person decides.",
        "12 of 100 sources could not be read.",
        "1 campaign is still in draft with open problems.",
    ]


def test_trust_bands_follow_the_status_rules() -> None:
    assert [trust_band(s) for s in (0, 54, 55, 74, 75, 100)] == [
        "below_55", "below_55", "55_to_74", "55_to_74", "75_to_100", "75_to_100",
    ]  # fmt: skip


def test_the_limit_is_for_each_address_and_ends_after_a_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    rate_limit.reset()
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(rate_limit.time, "monotonic", lambda: clock.now)
    check = rate_limit.at_most(2, "test")

    def call(address: str) -> None:
        check(SimpleNamespace(client=SimpleNamespace(host=address)))  # type: ignore[arg-type]

    call("a")
    clock.now += 30
    call("a")
    call("b")
    with pytest.raises(AppError, match="Try again in 30 seconds") as refused:
        call("a")
    assert refused.value.status == 429
    clock.now += 30
    call("a")
    with pytest.raises(AppError):
        call("a")


def test_addresses_do_not_fill_the_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    rate_limit.reset()
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(rate_limit.time, "monotonic", lambda: clock.now)
    monkeypatch.setattr(rate_limit, "_MOST_ADDRESSES", 3)
    check = rate_limit.at_most(2, "test")
    for n in range(12):
        check(SimpleNamespace(client=SimpleNamespace(host=str(n))))  # type: ignore[arg-type]
        clock.now += 61
    assert len(rate_limit._calls) <= 3


def test_the_notice_names_the_real_retention_period() -> None:
    days, privacy = str(get_settings().retention_days), registration_rules().privacy
    for texts in (privacy.en, privacy.te):
        assert any(days in sentence for sentence in texts)
