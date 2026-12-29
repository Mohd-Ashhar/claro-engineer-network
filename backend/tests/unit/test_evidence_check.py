"""What a passage has to show before it counts for a business. Firms and sites are fictional."""

from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

import pytest

from app.graph.contracts import EvidenceReading, Finding, SameBusiness
from app.models import SourceDocument
from app.services.entity_resolution import address_key, address_keys_in
from app.services.evidence_check import Checked, Firm, check_findings, check_register, mentions_firm, stated_date
from app.services.verification import Candidate, choose, how_many

ADDRESS = "H.No 1-2-3, Main Road, Hanamkonda - 506001"
KEY = address_key(ADDRESS) or ""


def firm(**changes: Any) -> Firm:
    values: dict[str, Any] = {
        "id": uuid4(),
        "names": ["Mango Orchard Solar"],
        "places": [("Hanamkonda", "Hanamkonda", "registered_office")],
        "registrations": frozenset({"TSRE990001"}),
        "domains": frozenset({"mangoorchard.example"}),
        "address_keys": frozenset({KEY}),
    }
    return Firm(**{**values, **changes})


def page(text: str, host: str = "list.example", **changes: Any) -> SourceDocument:
    values: dict[str, Any] = {
        "id": uuid4(),
        "source_url": f"https://{host}/",
        "source_type": "other",
        "source_name": host,
        "publisher_family": host,
        "access_mode": "fetched",
        "content_text": text,
        "extracted_content": {"title": text.split("\n")[0]},
        "date_basis": "none",
    }
    return SourceDocument(**{**values, **changes})


def check(
    source: SourceDocument, *findings: tuple[str, str], name: str = "Mango Orchard Solar", **about: Any
) -> Checked:
    reading = EvidenceReading(
        same_business=[SameBusiness(source=1, name_on_page=name)],
        findings=[Finding(source=1, kind=kind, excerpt=text) for kind, text in findings],  # type: ignore[arg-type]
    )
    return check_findings(reading, firm(**about), {1: source})


@pytest.mark.parametrize(
    ("text", "host", "why"),
    [
        ("Mango Orchard Solar\nWelcome", "mangoorchard.example", "own website"),
        ("Mango Orchard Solar\nRegn TSRE 990001", "list.example", "same registration number, TSRE990001"),
        ("Mango Orchard Solar\nSee mangoorchard.example", "list.example", "own web address"),
        ("Mango Orchard Solar\nDoor 1-2-3, Main Rd, Hanamkonda 506 001", "list.example", "door number and PIN"),
    ],
)
def test_something_firm_ties_a_source_to_the_business(text: str, host: str, why: str) -> None:
    ((claim, _),) = check(page(text, host)).claims
    assert (claim.type, claim.grounding) == ("business_identity", "grounded")
    assert why in claim.grounding_basis


def test_the_same_name_and_town_is_only_a_possible_match() -> None:
    source = page("Shops in Hanamkonda\nMango Orchard Solar, Hanamkonda. We install solar plants")
    checked = check(source, ("solar_services", "We install solar plants"))
    assert [c.grounding for c, _ in checked.claims] == ["partial", "partial"]
    assert "nothing proves that it is the same business" in checked.claims[0][0].grounding_basis


def test_the_same_name_somewhere_else_is_left_out() -> None:
    checked = check(
        page("Mango Orchard Solar, Pune\nWe install solar plants"), ("solar_services", "install solar plants")
    )
    assert checked.claims == []
    assert checked.dropped == {"not_the_same_place": 1, "source_not_accepted": 1}


@pytest.mark.parametrize("name", ["Papaya Orchard Solar", "Mango Orchard Solar Limited", "Solar Energy Solutions"])
def test_another_or_an_invented_name_is_left_out(name: str) -> None:
    source = page("Papaya Orchard Solar, Hanamkonda\nSolar Energy Solutions TSRE990001")
    assert check(source, name=name).claims == []


def test_every_mention_of_the_name_can_show_the_area() -> None:
    menu = f"Mango Orchard Solar\n{'Menu ' * 100}\n"
    (claim, _), *_ = check(page(f"{menu}Mango Orchard Solar is a solar company in Warangal")).claims
    assert (claim.type, claim.grounding) == ("business_identity", "partial")
    assert check(page(f"{menu}Mango Orchard Solar is a solar company in Pune")).dropped == {"not_the_same_place": 1}


def test_a_source_that_was_never_shown_is_ignored() -> None:
    reading = EvidenceReading(
        same_business=[SameBusiness(source=7, name_on_page="Mango Orchard Solar")],
        findings=[Finding(source=7, kind="solar_services", excerpt="We install solar plants")],
    )
    assert check_findings(reading, firm(), {}).claims == []


OWN = (
    "Mango Orchard Solar\nWe install solar plants\nOffice: Main Road, Hanamkonda\nWe serve Khammam\n"
    "We serve Warangal\nHanumakonda (formerly Warangal)"
)


@pytest.mark.parametrize(
    ("kind", "text", "result"),
    [
        ("solar_services", "We install solar plants", ("solar_services", "grounded", "supports")),
        # Quoted words that are not on the page prove nothing, however plausible.
        ("solar_services", "We install 500 solar plants", "quote_not_on_page"),
        ("solar_services", "Office: Main Road", ("solar_services", "partial", "supports")),
        ("office", "Office: Main Road, Hanamkonda", ("geographic_presence", "grounded", "supports")),
        ("service_area", "We serve Khammam", "place_not_in_area"),
        ("service_area", "We serve Warangal", ("geographic_presence", "grounded", "supports")),
        ("service_area", "Hanumakonda (formerly Warangal)", ("geographic_presence", "partial", "supports")),
        ("experience", "We install solar plants", "no_number_stated"),
        ("closed_or_barred", "We install solar plants", "closure_not_stated"),
    ],
)
def test_each_kind_of_finding_is_checked(kind: str, text: str, result: Any) -> None:
    checked = check(page(OWN, "mangoorchard.example"), (kind, text))
    if isinstance(result, str):
        assert checked.dropped == {result: 1}
    else:
        claim = checked.claims[-1][0]
        assert (claim.type, claim.grounding, claim.status) == result


def test_a_closed_firm_is_a_contradiction() -> None:
    source = page("Mango Orchard Solar (permanently closed)\nTSRE990001")
    claim = check(source, ("closed_or_barred", "permanently closed")).claims[-1][0]
    assert (claim.type, claim.status, claim.grounding) == ("operational_activity", "contradicts", "grounded")


def test_a_quote_far_from_the_name_on_a_shared_page_is_not_counted() -> None:
    text = f"Solar shops\nMango Orchard Solar TSRE990001\n{'filler ' * 100}\nWe install solar plants"
    assert check(page(text), ("solar_services", "We install solar plants")).claims[-1][0].grounding == "partial"


@pytest.mark.parametrize(
    ("text", "source", "dated", "basis"),
    [
        ("Solar plant finished in March 2026", {}, date(2026, 3, 1), "stated_in_text"),
        ("Solar plant finished", {}, None, "none"),
        # When a web page changed says nothing about when the work was done. A news article does.
        ("Solar plant finished", {"published_at": datetime(2026, 5, 2, tzinfo=UTC)}, None, "none"),
        (
            "Solar plant finished",
            {"published_at": datetime(2026, 5, 2, tzinfo=UTC), "source_type": "news", "date_basis": "page_metadata"},
            date(2026, 5, 2),
            "page_metadata",
        ),
    ],
)
def test_recent_work_needs_its_own_date(text: str, source: dict[str, Any], dated: date | None, basis: str) -> None:
    checked = check(page(f"Mango Orchard Solar TSRE990001\n{text}", **source), ("recent_work", text))
    claim = checked.claims[-1][0]
    assert (claim.type, claim.dated, claim.date_basis) == ("operational_activity", dated, basis)


@pytest.mark.parametrize("text", ["Serving since 2015", "Established in 2024", "© 2026 Mango Orchard Solar"])
def test_founding_years_and_copyright_lines_are_not_recent_work(text: str) -> None:
    checked = check(page(f"Mango Orchard Solar TSRE990001\n{text}"), ("recent_work", text))
    assert checked.dropped == {"not_recent_work": 1}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Awarded Aug 2025 and Sept 12, 2026", date(2026, 9, 1)),
        ("Completed in 2025", date(2025, 1, 1)),
        ("Market 2025 report", date(2025, 1, 1)),
        ("Target of 100 MW by 2030", None),
        ("500 kW plant", None),
    ],
)
def test_dates_in_a_sentence(text: str, expected: date | None) -> None:
    assert stated_date(text, date(2026, 12, 29)) == expected


def test_a_newly_found_website_is_recognised_only_with_proof() -> None:
    known: dict[str, Any] = {"domains": frozenset()}
    text = "Mango Orchard Solar\nHanamkonda"
    assert check(page(f"{text}\nTSRE990001", "mangoorchard.example"), **known).website is not None
    assert check(page(text, "mangoorchard.example"), **known).website is None
    # A profile of the firm on another site carries its name in the title, not in the address.
    assert check(page(f"{text}\nTSRE990001", "profiles.example"), **known).website is None


def test_several_pages_of_one_publisher_name_the_business_once() -> None:
    pages = {n: page(f"Mango Orchard Solar\nPage {n}", "mangoorchard.example") for n in (1, 2, 3)}
    reading = EvidenceReading(
        same_business=[SameBusiness(source=n, name_on_page="Mango Orchard Solar") for n in pages], findings=[]
    )
    assert len(check_findings(reading, firm(), pages).claims) == 1
    assert check_findings(reading, firm(found_on=frozenset({pages[2].id})), pages).claims == []


# --- Official register ----------------------------------------------------------


def register(name: str, number: str, key: str | None = None, category: str | None = None) -> SourceDocument:
    supplier = {"name": name, "registration": number, "address_key": key}
    return page("list", "register.example", extracted_content={"others": [supplier], "category": category})


@pytest.mark.parametrize(
    ("listed", "expected"),
    [
        (("Mango Orchard Solar Pvt Ltd", "TSRE990001"), [("supports", "grounded")] * 2),
        (("Mango Orchard Energies", "TSRE999999", KEY), [("supports", "grounded")] * 2),
        (("Mango Orchard Solar", "TSRE999999"), [("supports", "partial")] * 2),
        (("Mango Orchard Solar", "TSRE999999", None, "rooftop plants"), [("supports", "partial")] * 3),
        (("Papaya Traders", "TSRE990001"), [("contradicts", "grounded")]),
        (("Papaya Traders", "TSRE999999", KEY), []),
    ],
)
def test_a_firm_is_looked_up_in_the_whole_register(listed: Any, expected: list[tuple[str, str]]) -> None:
    claims = check_register(firm(), register(*listed), frozenset({KEY}))
    assert [(c.status, c.grounding) for c in claims] == expected


def test_address_keys_are_found_anywhere_on_a_page() -> None:
    text = f"About us\nCall us, 24-7 support\n{ADDRESS}\nBranch: 8-3-1/A, Hyderabad, 500 038"
    assert {KEY, address_key("8-3-1/A 500038")} <= address_keys_in(text)


def test_search_results_are_kept_only_if_they_name_the_business() -> None:
    assert mentions_firm(firm(), "MANGO ORCHARD SOLAR PVT LTD - Hanamkonda")
    assert mentions_firm(firm(), "Mango Orchards Solar, Warangal")
    assert not mentions_firm(firm(), "Best solar installers in Warangal")


# --- Choosing whom to check -------------------------------------------------------


def candidates(count: int) -> list[Candidate]:
    kinds = ["solar_epc", "official_register", "unknown"]
    return [
        Candidate(i := uuid4(), f"Firm {n}", "based_in" if n % 2 else "serves", kinds[n % 3], n, i)
        for n in range(count)
    ]


def test_the_choice_is_a_spread_and_includes_weak_firms() -> None:
    found = candidates(60)
    chosen = dict(choose(found, most=20, weak=4))
    picked = [c for c in found if c.id in chosen]
    assert len(chosen) == 20
    assert {(c.area_match, c.kind) for c in picked} == {(c.area_match, c.kind) for c in found}
    weakest = [c for c in picked if c.first_score < 4]
    assert len(weakest) == 4 and all("Weak first impression" in chosen[c.id] for c in weakest)
    assert max(c.first_score for c in picked) == 59


def test_one_record_of_each_possible_duplicate_is_chosen() -> None:
    a, b, c = candidates(3)
    same = Candidate(b.id, b.name, b.area_match, b.kind, 50, a.cluster)
    assert {i for i, _ in choose([a, same, c], most=20, weak=4)} == {b.id, c.id}


@pytest.mark.parametrize(("wanted", "checked"), [(1, 15), (10, 20), (20, 40), (200, 40)])
def test_two_businesses_are_checked_for_each_partner_wanted(wanted: int, checked: int) -> None:
    assert how_many(wanted) == checked
