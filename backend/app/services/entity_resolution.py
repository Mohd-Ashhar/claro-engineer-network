"""Decides whether two records are the same business.

Records are only merged automatically on two independent signals with no conflict.
Everything less certain goes to a person, because a wrong merge is harder to spot
and undo than a duplicate.
"""

import hashlib
import hmac
import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from rapidfuzz import fuzz

from app.config import get_settings

SAME_NAME = 92
SIMILAR_NAME = 70

_LEGAL = re.compile(
    r"\b(?:private|pvt|limited|ltd|llp|opc|inc|company|co|m s|messrs|proprietorship|partnership firm)\b"
)
# Words that most solar firms share. They say nothing about which firm it is.
_INDUSTRY = re.compile(
    r"\b(?:solar|energy|energies|energys|power|powers|systems?|solutions?|services?|technolog(?:y|ies)|epc|"
    r"renewables?|green|the|and|of|india|warangal|hanamkonda|hanumakonda|telangana)\b"
)
# 2-5-123, 11-25-976/A, 55-3-361/3
_DOOR = re.compile(r"(?<![\w/])(\d{1,3}(?:-\d{1,5}){1,4}(?:\s?/\s?[A-Za-z0-9]{1,5})*)(?![\w-])")
_PIN = re.compile(r"(?<!\d)([1-9]\d{2})\s?(\d{3})(?!\d)")
_ADDRESS_REACH = 200


def normalise_name(name: str) -> str:
    text = re.sub(r"[^\w& ]+", " ", name.lower().replace("m/s", " ")).replace("&", " and ")
    return " ".join(_LEGAL.sub(" ", " ".join(text.split())).split())


def core_name(name: str) -> str:
    """What is left after the words that many firms share. May be empty."""
    return " ".join(_INDUSTRY.sub(" ", normalise_name(name)).split())


def address_carries_name(name: str, host: str) -> bool:
    plain = re.sub(r"[^a-z0-9]", "", core_name(name) or normalise_name(name))
    return bool(plain) and plain in re.sub(r"[^a-z0-9]", "", host.lower())


def name_similarity(a: str, b: str) -> float:
    left, right = core_name(a), core_name(b)
    if not left or not right:
        left, right = normalise_name(a), normalise_name(b)
    joined = fuzz.ratio(left.replace(" ", ""), right.replace(" ", ""))
    return round(max(fuzz.token_sort_ratio(left, right), joined), 2)


def pin_code(text: str) -> str | None:
    found = _PIN.search(text)
    return "".join(found.groups()) if found else None


def address_key(address: str) -> str | None:
    """A keyed hash of door number and PIN: comparable, but not readable."""
    pin = pin_code(address)
    door = _DOOR.search(address)
    return _address_hash(door.group(1), pin) if pin and door else None


def address_keys_in(text: str) -> set[str]:
    """One key for every door number shortly before a PIN code."""
    return {
        _address_hash(door.group(1), "".join(pin.groups()))
        for pin in _PIN.finditer(text)
        for door in _DOOR.finditer(text[max(0, pin.start() - _ADDRESS_REACH) : pin.start()])
    }


def _address_hash(door: str, pin: str) -> str:
    text = f"{re.sub(r'\s', '', door).upper()}|{pin}"
    secret = get_settings().app_secret.get_secret_value().encode()
    return hmac.new(secret, f"address:{text}".encode(), hashlib.sha256).hexdigest()[:32]


@dataclass(frozen=True)
class Profile:
    id: UUID
    name: str
    created_at: datetime
    # (issuer, type, value), registrations only
    registrations: frozenset[tuple[str, str, str]] = frozenset()
    domains: frozenset[str] = frozenset()
    address_keys: frozenset[str] = frozenset()

    def absorb(self, other: "Profile") -> "Profile":
        return replace(
            self,
            registrations=self.registrations | other.registrations,
            domains=self.domains | other.domains,
            address_keys=self.address_keys | other.address_keys,
        )


@dataclass(frozen=True)
class Decision:
    action: Literal["merge", "review", "separate"]
    rule: str
    similarity: float
    signals: dict[str, Any] = field(default_factory=dict)


def compare(a: Profile, b: Profile) -> Decision:
    similarity = name_similarity(a.name, b.name)
    # A name made only of common words, such as "Solar Energy Solutions", identifies nobody.
    distinctive = bool(core_name(a.name)) and bool(core_name(b.name))
    same_name = similarity >= SAME_NAME
    same_registration = bool(a.registrations & b.registrations)
    same_domain = bool(a.domains & b.domains)
    same_address = bool(a.address_keys & b.address_keys)
    conflict = not same_registration and _different_numbers(a.registrations, b.registrations)
    signals = {
        "name_similarity": similarity,
        "distinctive_name": distinctive,
        "same_registration": same_registration,
        "same_domain": same_domain,
        "same_address": same_address,
        "different_registrations": conflict,
    }

    def decide(action: Literal["merge", "review", "separate"], rule: str) -> Decision:
        return Decision(action, rule, similarity, signals)

    if conflict:
        if same_name or same_address or same_domain:
            return decide("review", "different_registrations")
        return decide("separate", "different_registrations")
    if same_registration:
        if similarity >= SIMILAR_NAME:
            return decide("merge", "same_registration_and_similar_name")
        return decide("review", "same_registration_different_name")
    if same_name and distinctive and same_address:
        return decide("merge", "same_name_and_address")
    if same_name and distinctive and same_domain:
        return decide("merge", "same_name_and_domain")
    if same_domain:
        return decide("review", "same_domain_only")
    if same_name:
        return decide("review", "same_name_only")
    return decide("separate", "nothing_in_common")


def _different_numbers(a: Iterable[tuple[str, str, str]], b: Iterable[tuple[str, str, str]]) -> bool:
    """True if one issuer gave the two records different numbers."""
    kinds = {(issuer, kind) for issuer, kind, _ in a} & {(issuer, kind) for issuer, kind, _ in b}
    return any(
        {v for i, k, v in a if (i, k) == kind}.isdisjoint({v for i, k, v in b if (i, k) == kind}) for kind in kinds
    )


@dataclass(frozen=True)
class Merge:
    keep: UUID
    drop: UUID
    decision: Decision


@dataclass(frozen=True)
class Resolution:
    merges: list[Merge]
    reviews: list[tuple[UUID, UUID, Decision]]


def pair(a: UUID, b: UUID) -> tuple[UUID, UUID]:
    return (a, b) if a < b else (b, a)


def resolve(profiles: Iterable[Profile], fresh: set[UUID], settled: set[tuple[UUID, UUID]]) -> Resolution:
    """Compare every fresh record with every other record.

    A pair in `settled` has already been put to a person. It is left alone.
    """
    active = {p.id: p for p in profiles}
    merges: list[Merge] = []
    queue = sorted((i for i in fresh if i in active), key=lambda i: (active[i].created_at, i))
    while queue:
        current = active.get(queue.pop(0))
        if current is None:
            continue
        for other in list(active.values()):
            if other.id == current.id or pair(current.id, other.id) in settled:
                continue
            decision = compare(current, other)
            if decision.action != "merge":
                continue
            keep, drop = sorted(
                (current, other), key=lambda p: (p.id in fresh, not p.registrations, p.created_at, p.id)
            )
            merges.append(Merge(keep.id, drop.id, decision))
            del active[drop.id]
            active[keep.id] = keep.absorb(drop)
            settled = {_repoint(p, drop.id, keep.id) for p in settled}
            queue.append(keep.id)  # It now carries more signals, so it is compared again.
            fresh = fresh | {keep.id}
            break

    reviews = []
    ids = sorted(active)
    for index, left in enumerate(ids):
        for right in ids[index + 1 :]:
            if (left in fresh or right in fresh) and (left, right) not in settled:
                decision = compare(active[left], active[right])
                if decision.action == "review":
                    reviews.append((left, right, decision))
    return Resolution(merges, reviews)


def _repoint(ids: tuple[UUID, UUID], old: UUID, new: UUID) -> tuple[UUID, UUID]:
    return pair(*(new if i == old else i for i in ids))
