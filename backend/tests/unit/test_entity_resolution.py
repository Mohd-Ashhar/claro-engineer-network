"""Every row of the merge table. A wrong merge is worse than a duplicate."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.services.entity_resolution import (
    Profile,
    address_key,
    compare,
    core_name,
    name_similarity,
    normalise_name,
    pair,
    resolve,
)

REG_1, REG_2 = ("tgredco", "tgredco_registration", "TSRE990001"), ("tgredco", "tgredco_registration", "TSRE990002")
START = datetime(2026, 1, 1, tzinfo=UTC)


def profile(name: str, *, reg: Any = None, domain: str = "", address: str = "", age: int = 0) -> Profile:
    return Profile(
        id=uuid4(),
        name=name,
        created_at=START + timedelta(days=age),
        registrations=frozenset({reg} if reg else ()),
        domains=frozenset({domain} if domain else ()),
        address_keys=frozenset({address} if address else ()),
    )


@pytest.mark.parametrize(
    ("left", "right", "action"),
    [
        # Two signals and no conflict: merge.
        (dict(name="Orbit Solar", reg=REG_1), dict(name="Orbit Solar Systems Pvt Ltd", reg=REG_1), "merge"),
        (dict(name="Orbit Solar", address="k"), dict(name="M/s Orbit Solar Energy", address="k"), "merge"),
        (dict(name="Orbit Solar", domain="orbit.in"), dict(name="ORBIT SOLAR", domain="orbit.in"), "merge"),
        # One signal: a person decides.
        (dict(name="Orbit Solar", domain="group.in"), dict(name="Zenith Pumps", domain="group.in"), "review"),
        (dict(name="Orbit Solar"), dict(name="Orbit Solar"), "review"),
        (dict(name="Orbit Solar", reg=REG_1), dict(name="Zenith Pumps", reg=REG_1), "review"),
        # Same name and address but two registrations from one issuer: a conflict.
        (dict(name="Orbit Solar", reg=REG_1, address="k"), dict(name="Orbit Solar", reg=REG_2, address="k"), "review"),
        (
            dict(name="Orbit Solar", reg=REG_1, domain="o.in"),
            dict(name="Orbit Solar", reg=REG_2, domain="o.in"),
            "review",
        ),
        (dict(name="Orbit Solar", reg=REG_1), dict(name="Zenith Pumps", reg=REG_2), "separate"),
        # Only an address, or only common words.
        (dict(name="Orbit Solar", address="k"), dict(name="Zenith Pumps", address="k"), "separate"),
        (dict(name="Sri Balaji Solar"), dict(name="Sri Lakshmi Solar"), "separate"),
        (
            dict(name="Solar Energy Solutions", address="k"),
            dict(name="Solar Power Systems", address="k"),
            "separate",
        ),
        (
            dict(name="Solar Power Solutions", domain="d.in"),
            dict(name="Solar Power Solutions", domain="d.in"),
            "review",
        ),
    ],
)
def test_merge_table(left: Any, right: Any, action: str) -> None:
    a, b = profile(**left), profile(**right)
    assert compare(a, b).action == action
    assert compare(b, a).action == action


def test_names_are_compared_without_legal_forms_and_industry_words() -> None:
    assert normalise_name("M/s. ORBIT Solar Pvt. Ltd.,") == "orbit solar"
    assert core_name("Orbit Solar Energy Solutions LLP") == "orbit"
    assert core_name("Solar Energy Solutions") == ""
    assert name_similarity("Garuda Blue Solar", "GarudaBlue Solar Systems") == 100
    assert name_similarity("Sri Balaji Solar", "Sri Lakshmi Solar") < 70


def test_address_key_ignores_formatting_and_hides_the_address() -> None:
    key = address_key("H.No:12-4-161, 1st Floor, Hanamkonda-506001")
    assert key == address_key("#12-4-161 Ram Nagar, Hanamkonda 506 001")
    assert key and "161" not in key
    assert key != address_key("H.No:12-4-162, Hanamkonda-506001")
    assert address_key("Hanamkonda 506001") is None and address_key("H.No 12-4-161, Hanamkonda") is None


def test_a_merge_gives_the_record_more_to_match_on() -> None:
    register = profile("Orbit Solar", reg=REG_1, address="k", age=0)
    website = profile("Orbit Solar Energy", domain="orbit.in", address="k", age=1)
    listing = profile("Orbit Solar", domain="orbit.in", age=2)
    result = resolve([register, website, listing], {register.id, website.id, listing.id}, set())
    assert {m.drop for m in result.merges} == {website.id, listing.id}
    assert {m.keep for m in result.merges} == {register.id}
    assert result.reviews == []


def test_a_known_record_is_kept_over_a_new_one() -> None:
    known, new = profile("Orbit Solar", domain="orbit.in", age=5), profile("Orbit Solar", domain="orbit.in", age=9)
    (merge,) = resolve([new, known], {new.id}, set()).merges
    assert (merge.keep, merge.drop) == (known.id, new.id)


def test_a_pair_a_person_kept_separate_is_never_merged_or_raised_again() -> None:
    a, b = profile("Orbit Solar", domain="orbit.in"), profile("Orbit Solar", domain="orbit.in")
    result = resolve([a, b], {a.id, b.id}, {pair(a.id, b.id)})
    assert (result.merges, result.reviews) == ([], [])


def test_a_decision_follows_a_record_that_is_merged_later() -> None:
    a = profile("Orbit Solar", domain="orbit.in", age=0)
    b = profile("Orbit Solar", age=1)
    c = profile("Orbit Solar", domain="orbit.in", age=2)
    kept_separate = {pair(b.id, c.id)}
    result = resolve([a, b, c], {a.id, b.id, c.id}, kept_separate)
    assert [(m.keep, m.drop) for m in result.merges] == [(a.id, c.id)]
    assert result.reviews == []  # c is now a, and b was already judged different from it.


def test_older_records_are_not_compared_with_each_other_again() -> None:
    a, b, new = profile("Orbit Solar"), profile("Orbit Solar"), profile("Zenith Pumps")
    result = resolve([a, b, new], {new.id}, set())
    assert (result.merges, result.reviews) == ([], [])


def test_ids_are_ordered_the_way_the_database_requires() -> None:
    low, high = UUID(int=1), UUID(int=2)
    assert pair(high, low) == (low, high)
