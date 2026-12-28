from typing import Any

import pytest

from app.graph.contracts import PlannedQuery
from app.graph.nodes.goal_parser import check_goal
from app.graph.runtime import RunError
from app.models import AcquisitionGoal
from app.services.geography import geography
from app.services.search_plan import select_queries
from tests.fakes import parsed_goal


def goal(text: str = "Find 20 reliable solar installers near Warangal", **changes: Any) -> AcquisitionGoal:
    values = {
        "original_goal": text,
        "target_count": 20,
        "discovery_target": 50,
        "target_district": "Warangal",
        "target_state": "Telangana",
        "target_categories": [],
        "target_languages": ["en", "te"],
    }
    return AcquisitionGoal(**{**values, **changes})


@pytest.mark.parametrize(
    ("place", "district"),
    [
        ("Warangal", "Warangal"),
        ("near Warangal district", "Warangal"),
        ("HANUMAKONDA", "Hanamkonda"),
        ("Kazipet", "Hanamkonda"),
        ("Warangal Urban", "Hanamkonda"),
        ("Hyderabad", None),
        ("Karimnagar", None),
        ("Mulugu", None),
        ("Telangana", None),
    ],
)
def test_place_to_district(place: str, district: str | None) -> None:
    assert geography().district_of(place) == district


def test_goal_in_area_is_accepted_with_both_districts() -> None:
    result = check_goal(parsed_goal(), goal(target_district="Hanamkonda"))
    assert result.districts == ["Hanamkonda", "Warangal"]
    assert (result.target_count, result.discovery_target, result.notes) == (20, 50, [])


def test_goal_outside_the_area_is_rejected() -> None:
    text = "Find solar installers in Hyderabad and Warangal"
    with pytest.raises(RunError, match=r"covers Warangal and Hanamkonda only. The goal names Hyderabad\."):
        check_goal(parsed_goal(places_named=["Hyderabad", "Warangal"]), goal(text))


def test_a_place_the_model_invented_is_ignored() -> None:
    assert check_goal(parsed_goal(places_named=["Warangal", "Chennai"]), goal()).districts[0] == "Warangal"


def test_wider_area_is_narrowed_and_explained() -> None:
    result = check_goal(parsed_goal(places_named=["Telangana"]), goal("Find 20 solar installers in Telangana"))
    assert result.notes == ["The goal names Telangana. The search is limited to Warangal and Hanamkonda."]


def test_form_wins_when_the_numbers_differ() -> None:
    result = check_goal(parsed_goal(target_count=30), goal("Find 30 solar installers near Warangal"))
    assert result.target_count == 20
    assert "says 30" in result.notes[0]
    # A number that is not in the text was made up, so it is not mentioned.
    assert check_goal(parsed_goal(target_count=45), goal()).notes == []


def test_unrelated_goal_is_rejected() -> None:
    with pytest.raises(RunError, match="does not ask for solar installation partners"):
        check_goal(parsed_goal(is_partner_search=False), goal())


def _query(text: str, category: str = "solar_installer") -> PlannedQuery:
    return PlannedQuery(query=text, category=category)  # type: ignore[arg-type]


def test_queries_that_add_nothing_are_removed() -> None:
    kept, removed = select_queries(
        [
            _query("rooftop solar installer Warangal"),
            _query("best rooftop solar installers in Warangal"),
            _query("Warangal rooftop solar installer"),
            _query("rooftop solar installer Hanamkonda"),
            _query("rooftop solar installer Hyderabad"),
            _query("solar vendors Telangana"),
            _query("solar vendors Telangana", "government_empanelled"),
            _query("solar installer Warangal 98765 43210"),
        ]
    )
    assert [q.query for q in kept] == [
        "rooftop solar installer Warangal",
        "rooftop solar installer Hanamkonda",
        "solar vendors Telangana",
    ]
    assert removed == {"outside_area": 2, "contact_details": 1, "too_similar": 2}


def test_plan_is_capped() -> None:
    words = ("epc pump heater battery inverter cleaning repair roof farm school hospital street lamp dryer fence cold "
             "store mill temple clinic hotel office factory bank").split()  # fmt: skip
    kept, removed = select_queries([_query(f"solar {w} {w[::-1]} Warangal") for w in words])
    assert len(kept) == 20
    assert removed == {"over_limit": len(words) - 20}
