"""Offers and wording: what a campaign may never go out with."""

from decimal import Decimal
from typing import Any, get_args

import pytest

from app.graph.contracts import Condition, GroupOffers, Language, OfferPlan, OfferType, SegmentKey
from app.services.budget import Terms, check_offers, rupees
from app.services.campaign_rules import campaign_rules
from app.services.offer_mix import check_mix, settle
from app.services.scoring import rules
from app.services.segmentation import reason_for, segment_of
from app.services.wording import (
    check_amounts,
    check_message,
    check_statements,
    check_years,
    free_link,
    tidy,
    with_note,
    with_opt_out,
)

POOL = Decimal(50000)


def codes(problems: list[Any]) -> list[str]:
    return [p.code for p in problems]


def terms(*offers: tuple[str, int, int]) -> list[Terms]:
    return [Terms(kind, Decimal(reward), people) for kind, reward, people in offers]


def test_the_rules_file_covers_every_kind() -> None:
    file = campaign_rules()
    assert set(file.offers) == set(get_args(OfferType))
    assert set(file.conditions) == set(get_args(Condition))
    assert set(file.segments) == set(get_args(SegmentKey))
    assert set(file.standard_note) == set(file.opt_out) == set(get_args(Language))
    # The offers that code falls back to are switched on and differ.
    usual = [s.usual_offer for s in file.segments.values()]
    assert len(set(usual)) == len(usual) and all(file.offers[o].enabled for o in usual)
    # Each kind of solar work that earns points leads to exactly one group.
    work = [s.solar_work for s in file.segments.values()]
    assert sorted(work) == sorted(band for band, points in rules().fit["solar_services"].items() if points)
    assert set(file.audience.coverage) < set(rules().fit["coverage"])


@pytest.mark.parametrize(
    ("band", "group"),
    [
        ("epc", "established_epc"),
        ("installation", "small_contractors"),
        ("related", "independent_engineering"),
        ("none", None),
    ],
)
def test_the_group_follows_from_the_proven_work(band: str, group: str | None) -> None:
    assert segment_of("verified", fit(band)) == group


def fit(work: str, coverage: str = "based_in") -> list[dict[str, str]]:
    return [{"dimension": "coverage", "band": coverage}, {"dimension": "solar_services", "band": work}]


@pytest.mark.parametrize(
    ("status", "coverage", "addressed"),
    [
        ("partially_verified", "serves", True),
        ("needs_review", "based_in", False),
        ("insufficient_evidence", "based_in", False),
        ("verified", "state", False),  # Works in Telangana, but nothing proves that it works in the two districts.
        ("verified", "none", False),
    ],
)
def test_only_proven_businesses_of_the_area_are_addressed(status: str, coverage: str, addressed: bool) -> None:
    assert (segment_of(status, fit("installation", coverage)) is not None) == addressed


def test_the_reason_comes_from_the_score() -> None:
    lines = [{"dimension": "location", "reason": "Office in Parkal."}, {"dimension": "solar", "reason": "It installs."}]
    assert reason_for(lines) == "It installs. Office in Parkal."


# --- Offers -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("offers", "available", "expected"),
    [
        ([("joining_kit", 500, 20)], POOL, []),
        ([("joining_kit", 1000, 50)], POOL, []),  # Both limits, exactly.
        ([("joining_kit", 1001, 1)], POOL, ["reward_limit_exceeded"]),
        ([("joining_kit", 600, 5), ("referral_bonus", 600, 5)], POOL, ["reward_limit_exceeded"]),
        ([("joining_kit", 600, 5), ("referral_bonus", 400, 5)], POOL, []),
        ([("joining_kit", 1000, 51)], POOL, ["budget_exceeded"]),
        ([("joining_kit", 500, 20)], Decimal(9999), ["budget_exceeded"]),
        ([("joining_kit", 0, 20)], POOL, ["reward_missing"]),
        ([("joining_kit", -5, 20)], POOL, ["reward_missing"]),
        ([("joining_kit", 1, 0)], POOL, ["participants_invalid"]),
        ([("joining_kit", 1, 1001)], POOL, ["participants_invalid"]),
        ([("joining_kit", 300, 5), ("joining_kit", 300, 5)], POOL, ["offer_repeated"]),
        ([("faster_payment", 100, 5)], POOL, ["offer_not_allowed"]),
        ([("free_holiday", 100, 5)], POOL, ["offer_not_allowed"]),
        ([], POOL, ["offer_missing"]),
    ],
)
def test_offers_are_checked(offers: list[Any], available: Decimal, expected: list[str]) -> None:
    assert codes(check_offers(terms(*offers), available)) == expected


@pytest.mark.parametrize(
    ("amount", "shown"),
    [("0", "₹0"), ("999", "₹999"), ("50000", "₹50,000"), ("1234567.5", "₹12,34,567.50"), ("-1500", "-₹1,500")],
)
def test_rupees_are_written_the_indian_way(amount: str, shown: str) -> None:
    assert rupees(Decimal(amount)) == shown


# --- Promises -----------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Guaranteed income for every partner.",
        "You get guaranteed projects every month.",
        "Assured work in Warangal",
        "Enjoy a steady flow of solar projects.",
        "Earn ₹20,000 per month with us.",
        "Every month you can earn well.",
        "Boost your income with Claro.",
        "You will receive new solar projects from us.",
        "A permanent job with a salary",
        "Exclusive rights in your town",
        "Join our government-approved network",
        "Get faster payments from Claro",
        "There are no fees and guaranteed work.",
        "Not only guaranteed work, but training too.",
        "No joke: guaranteed income.",
        "హామీ ఉన్న ఆదాయం పొందండి.",
        "ప్రతి నెలా స్థిరమైన ఆదాయం పొందండి.",
        "మీకు నిరంతర ప్రాజెక్టులు వస్తాయి.",
        "మేము ప్రాజెక్టులు ఇస్తాము.",
        "శాశ్వత ఉద్యోగం పొందండి.",
        "త్వరిత చెల్లింపులు పొందండి.",
        "ఆదాయం హామీ, ఫీజు లేదు.",
        "గ్యా\u200cరంటీ ఆదాయం",  # An invisible character inside the word.
    ],
)
def test_promises_are_found(text: str) -> None:
    assert "promise" in codes(check_statements([text]))


@pytest.mark.parametrize(
    "text",
    [
        "We do not guarantee projects.",
        "Joining does not mean guaranteed work.",
        "Claro can't guarantee any income.",
        "Joining is not a permanent job.",
        "Take part in a training session on safe installation.",
        "Your work with solar pumps fits this network.",
        "Receive a joining kit once your registration is confirmed.",
        "Earn ₹300 for each engineer you recommend.",
        "ప్రాజెక్టులకు హామీ లేదు.",
        "ఆదాయానికి మేము హామీ ఇవ్వడం లేదు.",
        "సురక్షితమైన ఇన్‌స్టాలేషన్‌పై శిక్షణ పొందండి.",
        *campaign_rules().standard_note.values(),
        campaign_rules().sender,
        *(offer.what for offer in campaign_rules().offers.values() if offer.enabled),
    ],
)
def test_honest_statements_pass(text: str) -> None:
    assert check_statements([text]) == []


@pytest.mark.parametrize(
    "text",
    [
        "Hurry, join the network.",
        "Only 5 places left in this round.",
        "This is your last chance to join.",
        "Limited time offer for installers",
        "The registration closes on Friday.",
        "Do not miss this opportunity.",
        "Act now and get a kit.",
        "Please register as soon as possible.",
        "There are no fees, so hurry.",
        "త్వరపడండి, నెట్‌వర్క్‌లో చేరండి.",
        "వెంటనే నమోదు చేసుకోండి.",
        "పరిమిత సీట్లు మాత్రమే ఉన్నాయి.",
        "ఇది మీకు చివరి అవకాశం.",
        "ఈ అవకాశాన్ని వదులుకోకండి.",
    ],
)
def test_false_urgency_is_found(text: str) -> None:
    assert codes(check_statements([text])) == ["pressure"]


@pytest.mark.parametrize(
    "text",
    [
        "There is no hurry and no deadline.",
        "The registration takes a few minutes.",
        "We confirm your registration as soon as possible.",
        "Join now: the form is short.",
        "Our last message explained the training.",
        "తొందరపడాల్సిన అవసరం లేదు.",
        "ఇది ప్రామిస్ కాదు.",
        "మీకు వీలైనప్పుడు నమోదు చేసుకోండి.",
        *campaign_rules().opt_out.values(),
    ],
)
def test_calm_wording_passes(text: str) -> None:
    assert check_statements([text]) == []


@pytest.mark.parametrize(
    ("text", "wrong"),
    [
        ("Get ₹300 for each engineer", False),
        ("Get Rs. 300 or 300 rupees or 300/-", False),
        ("₹300, ₹300.", False),
        ("రూ. 300 పొందండి, అంటే 300 రూపాయలు", False),
        ("రూ. ౩౦౦ పొందండి", False),
        ("Call it 2026 with 20 partners", False),
        ("Get ₹3,000 today", True),
        ("Get Rs 500", True),
        ("500 రూపాయలు పొందండి", True),
        ("రూ.౫౦౦ పొందండి", True),
        ("₹1 lakh", True),
    ],
)
def test_amounts_must_match_a_cash_offer(text: str, wrong: bool) -> None:
    assert bool(check_amounts(text, [Decimal(300)])) is wrong


def test_costs_of_other_offers_are_not_quoted() -> None:
    (problem,) = check_amounts("A kit worth ₹500", [])
    assert problem.code == "amount_not_offered" and "no cash offer" in problem.message


# --- Messages -----------------------------------------------------------------

GOOD: dict[Language, dict[str, str]] = {
    "en": {"body": "Join the network: {link}", "follow_up": "Join: {link}"},
    "te": {"body": "మా నెట్‌వర్క్‌లో చేరండి: {link}", "follow_up": "ఇక్కడ చేరండి: {link}"},
}


def message(language: Language = "en", note: bool = True, opt_out: bool = True, **changes: str) -> list[str]:
    parts = {**GOOD[language], **changes}
    if note:
        parts["body"] = with_note(parts["body"], language)
    if opt_out:
        parts = {part: with_opt_out(text, language) if text.strip() else text for part, text in parts.items()}
    return codes(check_message(language, **parts, is_invitation=False, allowed=[]))


@pytest.mark.parametrize("language", ["en", "te"])
def test_a_complete_message_passes(language: Language) -> None:
    assert message(language) == []


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"note": False}, "note_missing"),
        ({"follow_up": "Join: {link}", "opt_out": False}, "opt_out_missing"),
        ({"body": "Join the network"}, "link_missing"),
        ({"follow_up": "Join the network"}, "link_missing"),
        ({"follow_up": " "}, "text_missing"),
        ({"body": "Join at www.claro.example/{link}"}, "web_address"),
        ({"body": "Join at claroenergy.in or {link}"}, "web_address"),
        ({"body": "Dear [Name], join: {link}"}, "placeholder"),
        ({"body": "Dear {name}, join: {link}"}, "placeholder"),
        ({"body": "Call 9000000001 or use {link}"}, "contact_details"),
        ({"body": "చేరండి {link}"}, "wrong_language"),
        ({"language": "te", "body": "వారంగల్\u200cలో చేరండి: {link}"}, "misspelt_name"),
        ({"language": "te", "body": "Join the network: {link}"}, "wrong_language"),
        ({"body": "x" * 900 + " {link}"}, "too_long"),
        ({"body": "Hurry and join: {link}"}, "pressure"),
        ({"body": "Guaranteed income: {link}"}, "promise"),
    ],
)
def test_a_message_with_a_fault_is_found(changes: dict[str, Any], expected: str) -> None:
    assert set(message(**changes)) == {expected}


def test_nothing_follows_the_link_directly() -> None:
    assert free_link("Register: {link}. Thank you.") == "Register: {link}\nThank you."
    assert free_link("Register: {link}.") == "Register: {link}"
    assert free_link("Use {link} to register.") == "Use {link} to register."


def test_an_invitation_has_no_link_because_it_is_on_the_page_itself() -> None:
    parts: dict[str, Any] = {"follow_up": None, "is_invitation": True, "allowed": []}
    assert check_message("en", body=with_note("Welcome to the network.", "en"), **parts) == []
    assert codes(check_message("en", body=with_note("Join: {link}", "en"), **parts)) == ["link_not_needed"]
    assert codes(check_message("en", body=with_note("A *kit* for you.", "en"), **parts)) == ["stars"]


def test_the_note_is_added_once_and_recognised_in_any_layout() -> None:
    once = with_note("Hello", "te")
    assert with_note(once, "te") == once
    assert with_note(once.replace(" ", "\n", 3), "te").count("హామీ") == 1
    assert tidy("  a   b \n\n\n\n c ") == "a b\n\nc"


@pytest.mark.parametrize(
    ("text", "years"),
    [
        ("Solar Partner Network 2024", ["2024"]),
        ("Join in 2023-24 or by March 2025.", ["2023", "2025"]),
        ("వరంగల్ సోలార్ నెట్‌వర్క్ 2024", ["2024"]),
        ("On the TGREDCO list of 2026", []),  # The facts name this year.
        ("₹2000 for each engineer, 2,000 rupees in all", []),
        ("PIN 506002, up to 20 engineers", []),
    ],
)
def test_a_year_must_come_from_the_facts(text: str, years: list[str]) -> None:
    problems = check_years([text], '{"list": "TGREDCO 2026"}')
    assert [p.message.split()[4].rstrip(",") for p in problems] == years


# --- Which offers each group gets ---------------------------------------------

GROUPS: list[SegmentKey] = ["established_epc", "independent_engineering", "small_contractors"]


def plan(**offers: tuple[Any, Any]) -> OfferPlan:
    return OfferPlan(
        groups=[
            GroupOffers(group=group, main_offer=main, second_offer=second, reason=f"For {group}")  # type: ignore[arg-type]
            for group, (main, second) in offers.items()
        ]
    )


def test_a_plan_that_works_is_kept() -> None:
    mixes = settle(
        GROUPS,
        plan(
            established_epc=("referral_bonus", None),
            independent_engineering=("onboarding_assistance", "training_support"),
            small_contractors=("joining_kit", "training_support"),
        ),
    )
    assert mixes["independent_engineering"].offers == ["onboarding_assistance", "training_support"]
    assert [m.reason for m in mixes.values()] == [f"For {g}" for g in GROUPS]


def test_a_plan_with_the_same_offers_for_all_is_changed() -> None:
    mixes = settle(GROUPS, plan(**{g: ("joining_kit", "training_support") for g in GROUPS}))
    assert len({m.offers[0] for m in mixes.values()}) == len({frozenset(m.offers) for m in mixes.values()}) == 3
    # The first one keeps its offers and its reason. The reasons of the others no longer fit.
    assert (mixes["established_epc"].offers, mixes["established_epc"].reason) == (
        ["joining_kit", "training_support"],
        "For established_epc",
    )
    assert mixes["independent_engineering"].reason is mixes["small_contractors"].reason is None


def test_two_offers_in_the_other_order_count_as_the_same() -> None:
    mixes = settle(
        ["established_epc", "small_contractors"],
        plan(
            established_epc=("referral_bonus", "joining_kit"),
            small_contractors=("joining_kit", "referral_bonus"),
        ),
    )
    assert [m.offers for m in mixes.values()] == [["referral_bonus", "joining_kit"], ["joining_kit"]]


def test_a_replacement_never_takes_the_offer_of_another_group() -> None:
    # Faster payment is switched off, and the usual offer of EPC companies is the choice of another group.
    mixes = settle(
        ["established_epc", "small_contractors"],
        plan(established_epc=("faster_payment", None), small_contractors=("referral_bonus", None)),
    )
    assert mixes["small_contractors"].offers == ["referral_bonus"]
    assert mixes["established_epc"].offers[0] not in ("faster_payment", "referral_bonus")


def test_without_a_plan_each_group_gets_its_usual_offer() -> None:
    usual = {g: [campaign_rules().segments[g].usual_offer] for g in GROUPS}
    assert {g: m.offers for g, m in settle(GROUPS, None).items()} == usual


def test_the_campaign_has_exactly_the_planned_offers() -> None:
    assert check_mix(["training_support", "joining_kit"], ["joining_kit", "training_support"]) == []
    for offered in (["joining_kit"], ["joining_kit", "referral_bonus"], []):
        assert codes(check_mix(offered, ["joining_kit", "training_support"])) == ["offers_not_planned"]
