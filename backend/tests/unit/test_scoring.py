"""Every band, the order of the status rules, and each judgment changed on its own. Firms are fictional."""

from dataclasses import replace
from datetime import date
from typing import Any
from uuid import uuid4

import pytest

from app.services.scoring import Assessment, Doubt, Item, Line, Subject, assess, rules

DATES = {
    "under_1_year": date(2026, 6, 1),
    "1_to_2_years": date(2025, 6, 1),
    "2_to_3_years": date(2024, 6, 1),
    "older": date(2020, 6, 1),
    "undated": None,
}
INSTALLS = "We install rooftop solar plants"


def item(claim: str, excerpt: str = "Orbit Solar", *, by: str = "first_party", **changes: Any) -> Item:
    families = {"official": "register.example", "first_party": "orbit.example", "independent_media": "news.example"}
    fresh = changes.pop("freshness", "undated")
    values: dict[str, Any] = {
        "id": uuid4(),
        "claim_type": claim,
        "value": {},
        "excerpt": excerpt,
        "status": "supports",
        "authenticity": by,
        "grounding": "grounded",
        "freshness": fresh,
        "dated": DATES[fresh],
        "family": families.get(by, "list.example"),
        "source_name": by,
    }
    return Item(**{**values, **changes})


def office(**changes: Any) -> Item:
    value = {"town": "Hanamkonda", "district": "Hanamkonda", "relation": "has an office in"}
    return item("geographic_presence", "Main Road, Hanamkonda", value=value, **changes)


def strong() -> list[Item]:
    """An official listing and a dated website that agree with each other: 91 points."""
    return [
        item("business_identity", by="official", freshness="under_1_year"),
        item("vendor_empanelment", by="official", freshness="under_1_year"),
        office(by="official", freshness="under_1_year"),
        item("business_identity"),
        item("solar_services", f"{INSTALLS} as an EPC company"),
    ]


def judge(items: list[Item], **about: Any) -> Assessment:
    return assess(Subject(name="Orbit Solar", items=items, **about))


def line(result: Assessment, dimension: str) -> Line:
    return next(x for x in [*result.trust, *result.fit] if x.dimension == dimension)


def test_the_weights_add_up_to_100() -> None:
    for group in (rules().trust, rules().fit):
        assert sum(max(bands.values()) for bands in group.values()) == 100
        assert all(min(bands.values()) == 0 for bands in group.values())


@pytest.mark.parametrize(
    ("items", "band", "points"),
    [
        ([item("business_identity", by="official")], "official", 20),
        ([item("business_identity"), item("business_identity", by="independent_media")], "consistent", 15),
        ([item("business_identity"), item("business_identity")], "single", 8),
        ([item("business_identity"), item("business_identity", by="unverified")], "single", 8),
        ([item("business_identity", by="unverified")], "none", 0),
        ([], "none", 0),
    ],
)
def test_identity(items: list[Item], band: str, points: int) -> None:
    found = line(judge(items), "identity")
    assert (found.band, found.points, found.maximum) == (band, points, 20)


@pytest.mark.parametrize(
    ("items", "trust", "fit"),
    [
        ([item("solar_services", "Leading solar EPC company")], 25, 35),
        ([item("solar_services", "Turnkey solar projects")], 25, 35),
        ([item("solar_services", INSTALLS)], 20, 28),
        # An official list that states the category needs no further words.
        ([item("solar_services", "Row 7", by="official", value={"services": ["rooftop_installation"]})], 20, 28),
        # The model's own label is not enough.
        ([item("solar_services", "Solar shop", value={"services": ["rooftop_installation"]})], 10, 12),
        ([item("vendor_empanelment", by="official")], 10, 12),
        ([item("business_identity", "Orbit Solar EPC installers")], 0, 0),
    ],
)
def test_solar_work(items: list[Item], trust: int, fit: int) -> None:
    result = judge(items)
    assert (line(result, "solar").points, line(result, "solar_services").points) == (trust, fit)


@pytest.mark.parametrize(
    ("items", "band", "trust", "fit"),
    [
        ([office()], "based_in", 15, 25),
        ([item("geographic_presence", value={"district": "Warangal", "relation": "serves"})], "serves", 10, 17),
        ([item("vendor_empanelment", by="official")], "state", 5, 8),
        ([item("solar_services", "Solar plants across Telangana")], "state", 5, 8),
        ([office(grounding="partial")], "none", 0, 0),
    ],
)
def test_location(items: list[Item], band: str, trust: int, fit: int) -> None:
    result = judge(items)
    assert (line(result, "location").band, line(result, "location").points) == (band, trust)
    assert line(result, "coverage").points == fit


@pytest.mark.parametrize(
    ("freshness", "points"),
    [("under_1_year", 15), ("1_to_2_years", 10), ("2_to_3_years", 5), ("older", 3), ("undated", 0)],
)
def test_recency_uses_the_newest_date(freshness: str, points: int) -> None:
    found = judge([item("business_identity", freshness=freshness), item("business_identity", freshness="undated")])
    assert line(found, "recency").points == points
    if freshness != "undated":
        with_old = judge([item("business_identity", freshness=f) for f in ("older", freshness)])
        assert line(with_old, "recency").points == points


@pytest.mark.parametrize(
    ("publishers", "points"),
    [
        (["official", "first_party", "independent_media"], 15),
        (["official", "first_party"], 10),
        (["official", "official"], 4),
        # A source nobody can vouch for lifts a single source by one step, never to the top.
        (["official", "unverified"], 10),
        (["official", "first_party", "unverified"], 10),
        (["unverified"], 4),
        ([], 0),
    ],
)
def test_corroboration_counts_publishers(publishers: list[str], points: int) -> None:
    assert line(judge([item("business_identity", by=p) for p in publishers]), "corroboration").points == points


def test_lists_of_one_register_are_named_as_one_publisher() -> None:
    lists = [item("business_identity", by="official", source_name=f"Register {year}") for year in (2025, 2024)]
    found = line(judge([*lists, item("business_identity", source_name="Orbit website")]), "corroboration")
    assert found.reason == "More than one publisher describes the same business: Register 2025 and Orbit website."


@pytest.mark.parametrize(
    ("items", "operations", "readiness"),
    [
        (
            [
                item("vendor_empanelment", by="official", freshness="under_1_year"),
                item("operational_activity", freshness="1_to_2_years"),
            ],
            10,
            10,
        ),
        ([item("vendor_empanelment", by="official", freshness="under_1_year")], 6, 10),
        # Two projects on one site are one sign, not two.
        ([item("operational_activity", freshness="under_1_year") for _ in range(2)], 6, 6),
        ([item("vendor_empanelment", by="official", freshness="2_to_3_years")], 2, 0),
        ([item("operational_activity")], 2, 0),
        ([], 0, 0),
    ],
)
def test_signs_of_activity(items: list[Item], operations: int, readiness: int) -> None:
    result = judge(items)
    assert (line(result, "operations").points, line(result, "readiness").points) == (operations, readiness)


@pytest.mark.parametrize(
    ("words", "points", "basis"),
    [
        (f"{INSTALLS} and offer solar maintenance", 20, "evidenced"),
        (INSTALLS, 12, "evidenced"),
        ("Solar repair shop", 12, "evidenced"),
        ("Solar dealer", 0, "unknown"),
    ],
)
def test_installation_and_maintenance(words: str, points: int, basis: str) -> None:
    found = line(judge([item("solar_services", words)]), "capability")
    assert (found.points, found.basis) == (points, basis)


@pytest.mark.parametrize(
    ("claim", "words", "points"),
    [
        ("business_identity", "Orbit Solar | Rooftop and Commercial Solar EPC", 25),
        ("operational_activity", "Installed a 5 kW rooftop solar plant in May 2026", 20),
        ("experience", "15 years of solar maintenance", 10),
        ("experience", "15 years of installing kitchens", 0),
        ("geographic_presence", "We install solar plants in Warangal", 0),
        # What a firm is called says nothing about what it does.
        ("business_identity", "Orbit Solar", 0),
        ("solar_services", "Orbit Solar sells solar lamps", 10),
    ],
)
def test_any_statement_about_the_work_counts(claim: str, words: str, points: int) -> None:
    assert line(judge([item(claim, words)]), "solar").points == points


def test_a_firm_named_after_epc_has_to_state_it() -> None:
    named = assess(Subject(name="Orbit Solar EPC", items=[item("solar_services", "Orbit Solar EPC, solar shop")]))
    assert line(named, "solar").band == "related"


@pytest.mark.parametrize(
    ("categories", "words", "points"),
    [
        (["solar_contractor"], INSTALLS, 10),
        (["solar_contractor"], "Solar EPC company", 10),
        (["solar_epc"], INSTALLS, 5),
        (["maintenance_agency"], "Solar panel cleaning", 10),
        ([], INSTALLS, 10),
        (["solar_epc"], "", 0),
    ],
)
def test_match_with_the_goal(categories: list[str], words: str, points: int) -> None:
    items = [item("solar_services", words)] if words else []
    assert line(judge(items, goal_categories=categories), "goal_match").points == points


# --- One judgment at a time ---------------------------------------------------


def test_a_well_supported_firm_is_verified() -> None:
    result = judge(strong())
    assert (result.status, result.trust_score) == ("verified", 91)
    assert all(x.evidence_ids for x in result.trust if x.points)


def test_authentic_but_stale() -> None:
    result = judge([replace(i, freshness="older", dated=DATES["older"]) for i in strong()])
    assert line(result, "identity").points == 20
    assert (line(result, "recency").points, line(result, "operations").points) == (3, 2)
    assert result.trust_score == 75 and result.status == "partially_verified"
    assert "nothing is dated within the last 3 years" in result.status_reason


def test_fresh_but_unverified() -> None:
    result = judge(
        [replace(i, authenticity="unverified", freshness="under_1_year", dated=DATES["under_1_year"]) for i in strong()]
    )
    assert line(result, "recency").points == 15
    assert line(result, "identity").points == 0
    assert result.status == "insufficient_evidence"


def test_authentic_but_not_grounded() -> None:
    result = judge([replace(i, grounding="partial") for i in strong()])
    assert (result.trust_score, result.fit_score, result.status) == (0, 0, "insufficient_evidence")
    assert not any(x.evidence_ids for x in [*result.trust, *result.fit])


# --- Status -------------------------------------------------------------------


def closed(**changes: Any) -> Item:
    return item("operational_activity", "Permanently closed", status="contradicts", by="directory", **changes)


@pytest.mark.parametrize(
    "about",
    [
        {"items": [*strong(), closed()]},
        {"items": strong(), "identifiers": [("tgredco", "tgredco_registration", n) for n in ("TSRE1", "TSRE2")]},
        {"items": strong(), "identifiers": [("web", "web_domain", d) for d in ("orbit.example", "sunny.example")]},
        {"items": strong(), "doubts": [Doubt("Orbit Solar Co", "different_registrations")]},
    ],
)
def test_a_material_mismatch_beats_a_high_score(about: dict[str, Any]) -> None:
    result = assess(Subject(name="Orbit Solar", **about))
    assert result.trust_score >= 75
    assert result.status == "needs_review"
    assert any(m.material and m.description == result.status_reason for m in result.mismatches)


@pytest.mark.parametrize(
    "about",
    [
        {"items": [*strong(), closed(grounding="partial")]},
        {"items": strong(), "identifiers": [("web", "web_domain", d) for d in ("orbit.example", "orbit.co.in")]},
        {"items": strong(), "doubts": [Doubt("Orbit Solar Co", "same_name_only")]},
    ],
)
def test_a_possible_mismatch_is_shown_but_decides_nothing(about: dict[str, Any]) -> None:
    result = assess(Subject(name="Orbit Solar", **about))
    assert result.status == "verified"
    assert not any(m.material for m in result.mismatches)


def test_the_same_doubt_is_stated_once() -> None:
    twice = [Doubt("Orbit Solar Co", "same_name_only")] * 2
    assert len(judge(strong(), doubts=twice).mismatches) == 1


def test_a_closed_firm_is_negative_not_unknown() -> None:
    result = judge([*strong(), closed()])
    assert (line(result, "readiness").basis, line(result, "readiness").points) == ("negative", 0)
    assert line(judge([]), "readiness").basis == "unknown"


def test_a_number_that_belongs_to_another_firm_is_not_a_closure() -> None:
    clash = item("business_identity", "Sunny Power | Regn. No. TSRE1", by="official", status="contradicts")
    result = judge([*strong(), clash])
    assert [(m.kind, m.material) for m in result.mismatches] == [("number_of_another_firm", True)]
    assert result.status == "needs_review"
    assert line(result, "readiness").basis == line(result, "operations").basis == "evidenced"


def test_important_claims_come_before_the_score() -> None:
    no_solar = judge([i for i in strong() if i.claim_type not in ("solar_services", "vendor_empanelment")])
    assert (no_solar.trust_score, no_solar.status) == (60, "insufficient_evidence")
    nobody = judge([item("solar_services", INSTALLS), office(freshness="under_1_year")])
    assert nobody.status == "insufficient_evidence" and "No source establishes" in nobody.status_reason


def test_a_listing_alone_is_only_partly_verified() -> None:
    result = judge(strong()[:3])
    assert (result.trust_score, result.status) == (70, "partially_verified")
    assert "no source states that it installs solar systems" in result.status_reason
    assert "A source that states it installs solar systems" in result.missing


def test_a_lone_undated_website_is_not_enough() -> None:
    result = judge([item("business_identity"), item("solar_services", INSTALLS), office()])
    assert (result.trust_score, result.status) == (47, "insufficient_evidence")
    assert result.fit_score > 60  # Suitable on paper, but not proven.


def test_an_unknown_firm_gets_nothing_and_says_what_is_missing() -> None:
    result = judge([])
    assert (result.trust_score, result.fit_score, result.status) == (0, 0, "insufficient_evidence")
    assert len(result.missing) == 7
    assert {x.basis for x in [*result.trust, *result.fit]} == {"unknown"}
