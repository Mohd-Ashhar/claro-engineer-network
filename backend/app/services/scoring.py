"""Turns evidence into two scores and a status. Pure functions, no model.

Only evidence that supports a claim and is fully grounded earns points. Trust says how
well the sources prove what we know. Fit says how suitable the firm looks. The points
come from config/scoring.yaml.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from functools import lru_cache
from typing import Any, Literal
from uuid import UUID

import yaml
from pydantic import BaseModel

from app.config import CONFIG_DIR
from app.services.entity_resolution import address_carries_name
from app.services.solar import mentions_solar

Status = Literal["verified", "partially_verified", "needs_review", "insufficient_evidence"]
Bands = dict[str, int]

_EPC = re.compile(r"\bepc\b|\bengineering,? (?:and )?procurement\b|\bturn-?\s?key\b|ఈపీసీ", re.I)
_INSTALL = re.compile(r"\binstall\w*|\bcommission(?:ed|ing)\b|\bfitt(?:ed|ing)\b|అమర్చ|ఇన్\u200c?స్టాల", re.I)
_MAINTAIN = re.compile(
    r"\bmaint(?:ain\w*|enance)\b|\brepair\w*|\bo\s?&\s?m\b|\bamc\b|\bcleaning\b|\bafter[- ]sales?\b|\bservicing\b", re.I
)
_MAY_STATE_WORK = ("business_identity", "experience", "operational_activity")
_FRESHNESS = ("under_1_year", "1_to_2_years", "2_to_3_years", "older", "undated")
_RECENT = _FRESHNESS[:2]
_AGE = {
    "under_1_year": "less than a year old",
    "1_to_2_years": "1 to 2 years old",
    "2_to_3_years": "2 to 3 years old",
    "older": "more than 3 years old",
}


_CLOSED = "A source says it has closed or been barred."


class Rules(BaseModel):
    version: str
    trust: dict[str, Bands]
    fit: dict[str, Bands]
    status: dict[str, int]
    goal_match: dict[str, Literal["epc", "install", "maintain"]]
    selection: dict[str, int]
    agent: dict[str, int]


@lru_cache
def rules() -> Rules:
    return Rules.model_validate(yaml.safe_load((CONFIG_DIR / "scoring.yaml").read_text()))


@dataclass(frozen=True)
class Item:
    """One piece of evidence, as the rules see it."""

    id: UUID
    claim_type: str
    value: dict[str, Any]
    excerpt: str
    status: str
    authenticity: str
    grounding: str
    freshness: str
    dated: date | None
    # Everything one publisher says counts once.
    family: str
    source_name: str

    # The excerpt without the firm's name: "Sunrise EPC Services" is a name, not a statement.
    words: str = ""

    @property
    def counts(self) -> bool:
        return self.status == "supports" and self.grounding == "grounded"


@dataclass(frozen=True)
class Doubt:
    """Another record that may be the same business and waits for a person."""

    name: str
    rule: str


@dataclass(frozen=True)
class Subject:
    name: str
    items: Sequence[Item]
    # (issuer, type, value)
    identifiers: Sequence[tuple[str, str, str]] = ()
    doubts: Sequence[Doubt] = ()
    goal_categories: Sequence[str] = ()


@dataclass(frozen=True)
class Line:
    """The points for one dimension, why they were given and what they rest on."""

    dimension: str
    points: int
    maximum: int
    band: str
    reason: str
    # evidenced, unknown (nothing found) or negative (a source says otherwise)
    basis: Literal["evidenced", "unknown", "negative"]
    evidence_ids: list[UUID] = field(default_factory=list)


@dataclass(frozen=True)
class Mismatch:
    kind: str
    # A material mismatch sends the business to a person, whatever its score.
    material: bool
    description: str
    evidence_ids: list[UUID] = field(default_factory=list)


@dataclass(frozen=True)
class Assessment:
    trust: list[Line]
    fit: list[Line]
    mismatches: list[Mismatch]
    missing: list[str]
    status: Status
    status_reason: str
    summary: str
    recommendation: str

    @property
    def trust_score(self) -> int:
        return sum(line.points for line in self.trust)

    @property
    def fit_score(self) -> int:
        return sum(line.points for line in self.fit)


def assess(subject: Subject) -> Assessment:
    counted = [replace(i, words=_without_names(i, subject.name)) for i in subject.items if i.counts]
    mismatches = _mismatches(subject)
    closed = [
        i
        for i in subject.items
        if i.status == "contradicts" and i.claim_type == "operational_activity" and i.grounding == "grounded"
    ]
    trust = [
        _identity(counted),
        _solar(counted),
        _location(counted),
        _recency(counted),
        _corroboration(counted),
        _operations(counted, closed),
    ]
    fit = _fit(subject, counted, trust, closed)
    status, reason = _status(trust, counted, mismatches)
    return Assessment(
        trust=trust,
        fit=fit,
        mismatches=mismatches,
        missing=_missing(trust, counted),
        status=status,
        status_reason=reason,
        summary=_summary(subject.name, trust, counted),
        recommendation=_recommendation(status, trust, mismatches),
    )


def capabilities(items: Iterable[Item]) -> dict[str, list[Item]]:
    """What the quoted words say the firm does with solar equipment."""
    shown: dict[str, list[Item]] = {"epc": [], "install": [], "maintain": [], "related": []}
    for item in items:
        if item.claim_type == "vendor_empanelment":
            # The state's renewable energy agency lists the firm, but may not say what for.
            shown["related"].append(item)
            continue
        # A page title or a dated project can state the work as clearly as a list of services.
        stated = item.claim_type == "solar_services"
        if not stated and not (item.claim_type in _MAY_STATE_WORK and mentions_solar(item.words)):
            continue
        shown["related"].append(item)
        official = item.authenticity == "official" and "rooftop_installation" in item.value.get("services", [])
        if (stated and official) or _INSTALL.search(item.words):
            shown["install"].append(item)
        if _EPC.search(item.words):
            shown["epc"].append(item)
        if _MAINTAIN.search(item.words):
            shown["maintain"].append(item)
    return shown


def _without_names(item: Item, name: str) -> str:
    names = sorted({name, str(item.value.get("name", ""))} - {""}, key=len, reverse=True)
    return re.sub("|".join(re.escape(n) for n in names), " ", item.excerpt, flags=re.IGNORECASE)


def states_installation(text: str) -> bool:
    return bool(_EPC.search(text) or _INSTALL.search(text))


# --- Evidence trust -----------------------------------------------------------


def _line(group: Literal["trust", "fit"], dimension: str, band: str, reason: str, items: Iterable[Item] = ()) -> Line:
    bands = (rules().trust if group == "trust" else rules().fit)[dimension]
    ids = list(dict.fromkeys(i.id for i in items))
    return Line(
        dimension, bands[band], max(bands.values()), band, reason, "evidenced" if bands[band] else "unknown", ids
    )


def _identity(counted: Sequence[Item]) -> Line:
    named = [i for i in counted if i.claim_type == "business_identity"]
    known = [i for i in named if i.authenticity != "unverified"]
    if official := [i for i in known if i.authenticity == "official"]:
        return _line("trust", "identity", "official", f"Listed in an official register: {_names(official)}.", official)
    families = {i.family for i in known}
    if len(families) > 1:
        reason = f"{len(families)} separate publishers give the same business: {_names(known)}."
        return _line("trust", "identity", "consistent", reason, known)
    if known:
        return _line("trust", "identity", "single", f"Only one known publisher names it: {_names(known)}.", known)
    if named:
        reason = "Only named in search summaries or by unknown publishers, which cannot prove who a business is."
        return _line("trust", "identity", "none", reason, named)
    return _line("trust", "identity", "none", "No source establishes who this business is.")


def _solar(counted: Sequence[Item]) -> Line:
    shown = capabilities(counted)
    if shown["epc"]:
        return _line("trust", "solar", "epc", "A source says it designs and builds solar plants (EPC).", shown["epc"])
    if shown["install"]:
        return _line("trust", "solar", "installation", "A source says it installs solar systems.", shown["install"])
    stated = [i for i in shown["related"] if i.claim_type != "vendor_empanelment"]
    if stated:
        return _line("trust", "solar", "related", "Sources mention solar work, but not installation.", stated)
    if shown["related"]:
        reason = "The state's renewable energy agency lists it as a supplier, without saying for what kind of work."
        return _line("trust", "solar", "related", reason, shown["related"])
    return _line("trust", "solar", "none", "No source shows what solar work it does.")


def _location(counted: Sequence[Item]) -> Line:
    placed = [i for i in counted if i.claim_type == "geographic_presence"]
    if offices := [i for i in placed if i.value.get("relation") == "has an office in"]:
        towns = ", ".join(sorted({str(i.value.get("town")) for i in offices}))
        return _line("trust", "location", "based_in", f"A source gives an address or office in {towns}.", offices)
    if placed:
        districts = " and ".join(sorted({str(i.value.get("district")) for i in placed}))
        reason = f"A source says it works in {districts}. No office there was found."
        return _line("trust", "location", "serves", reason, placed)
    in_state = [
        i for i in counted if i.claim_type == "vendor_empanelment" or re.search(r"telangana|hyderabad", i.excerpt, re.I)
    ]
    if in_state:
        reason = "Sources show it works in Telangana, but not clearly in Warangal or Hanamkonda."
        return _line("trust", "location", "state", reason, in_state)
    return _line("trust", "location", "none", "No source clearly shows where it works.")


def _recency(counted: Sequence[Item]) -> Line:
    dated = [i for i in counted if i.dated]
    if not dated:
        return _line("trust", "recency", "undated", "None of the sources gives a date.")
    band = min((i.freshness for i in dated), key=_FRESHNESS.index)
    newest = max((i for i in dated if i.freshness == band), key=lambda i: i.dated or date.min)
    reason = f"The newest dated source is {_AGE[band]}: {newest.source_name}."
    return _line("trust", "recency", band, reason, [newest])


def _corroboration(counted: Sequence[Item]) -> Line:
    named = [i for i in counted if i.claim_type == "business_identity"]
    known = {i.family for i in named if i.authenticity != "unverified"}
    others = {i.family for i in named} - known
    if len(known) > 2:
        support = [i for i in named if i.family in known]
        reason = f"{len(known)} separate publishers describe the same business: {_publishers(support)}."
        return _line("trust", "corroboration", "two_or_more", reason, support)
    if len(known) == 2 or (known and others):
        reason = f"More than one publisher describes the same business: {_publishers(named)}."
        return _line("trust", "corroboration", "one", reason, named)
    if named:
        reason = f"Everything comes from one publisher: {_names(named)}."
        if len(others) > 1:
            reason = "No known publisher confirms it, only search summaries or unknown sites."
        return _line("trust", "corroboration", "single", reason, named)
    return _line("trust", "corroboration", "none", "No source names the business.")


def _activity(counted: Sequence[Item]) -> tuple[list[Item], list[Item], list[Item]]:
    """Current supplier listings, dated recent activity, and older or undated signs of either."""
    listed = [i for i in counted if i.claim_type == "vendor_empanelment"]
    active = [i for i in counted if i.claim_type == "operational_activity"]
    past = [i for i in [*listed, *active] if i.freshness not in _RECENT]
    return [i for i in listed if i.freshness in _RECENT], [i for i in active if i.freshness in _RECENT], past


def _operations(counted: Sequence[Item], closed: Sequence[Item]) -> Line:
    listed, active, past = _activity(counted)
    if closed:
        return replace(_line("trust", "operations", "none", _CLOSED, closed), basis="negative")
    signs = ["it is on the current official supplier list"] if listed else []
    signs += [f"{name} shows recent work" for name in sorted({i.source_name for i in active})]
    if signs:
        reason = f"{'; '.join(signs)}."
        band = "several" if len(signs) > 1 else "one"
        return _line("trust", "operations", band, reason[0].upper() + reason[1:], [*listed, *active])
    if past:
        return _line("trust", "operations", "historical", "The only signs of activity are old or have no date.", past)
    return _line("trust", "operations", "none", "No source shows recent activity.")


# --- Partnership fit ----------------------------------------------------------


def _fit(subject: Subject, counted: Sequence[Item], trust: Sequence[Line], closed: Sequence[Item]) -> list[Line]:
    shown, by = capabilities(counted), {line.dimension: line for line in trust}

    def same(dimension: str, line: Line) -> Line:
        return replace(_line("fit", dimension, line.band, line.reason), evidence_ids=line.evidence_ids)

    able = [k for k in ("install", "maintain") if shown[k] or (k == "install" and shown["epc"])]
    capability_items = [*shown["epc"], *shown["install"], *shown["maintain"]]
    if len(able) == 2:
        capability = _line(
            "fit", "capability", "both", "Sources state both installation and maintenance.", capability_items
        )
    elif able:
        found, lacking = ("installation", "maintenance") if able == ["install"] else ("maintenance", "installation")
        reason = f"Sources state {found}. Nothing was found about {lacking}."
        capability = _line("fit", "capability", "one", reason, capability_items)
    else:
        capability = _line("fit", "capability", "none", "Nothing was found about installation or maintenance.")

    listed, active, _ = _activity(counted)
    if closed:
        readiness = replace(_line("fit", "readiness", "none", _CLOSED, closed), basis="negative")
    elif listed:
        readiness = _line("fit", "readiness", "empanelled", "It is on the current official supplier list.", listed)
    elif active:
        readiness = _line("fit", "readiness", "active", "A dated source shows recent work.", active)
    else:
        readiness = _line("fit", "readiness", "none", "No current listing or recent dated work was found.")

    return [
        same("solar_services", by["solar"]),
        same("coverage", by["location"]),
        capability,
        readiness,
        _goal_match(subject.goal_categories, shown),
    ]


def _goal_match(categories: Sequence[str], shown: dict[str, list[Item]]) -> Line:
    wanted = {rules().goal_match[c] for c in categories if c in rules().goal_match} or {"install"}
    # Building plants includes installing them.
    have = {**shown, "install": [*shown["install"], *shown["epc"]]}
    if matching := [i for need in sorted(wanted) for i in have[need]]:
        return _line("fit", "goal_match", "match", "It does the kind of work the goal asks for.", matching)
    if shown["related"]:
        reason = "It is linked to solar work, but not shown to do what the goal asks for."
        return _line("fit", "goal_match", "adjacent", reason, shown["related"])
    return _line("fit", "goal_match", "none", "Nothing shows the kind of work the goal asks for.")


# --- Mismatches, status and text ----------------------------------------------


def _mismatches(subject: Subject) -> list[Mismatch]:
    found = []
    numbers: dict[tuple[str, str], set[str]] = {}
    for issuer, kind, value in subject.identifiers:
        numbers.setdefault((issuer, kind), set()).add(value)
    sites = numbers.pop(("web", "web_domain"), set())
    for (issuer, _), values in sorted(numbers.items()):
        if len(values) > 1:
            text = f"Its sources give different {issuer.upper()} registration numbers: {', '.join(sorted(values))}."
            found.append(Mismatch("different_registrations", True, text))
    strange = sorted(s for s in sites if not address_carries_name(subject.name, s))
    if len(sites) > 1 and strange:
        text = f"{len(sites)} websites present themselves as this business. {', '.join(strange)} may be a copy."
        found.append(Mismatch("second_website", True, text))
    for item in subject.items:
        if item.status != "contradicts":
            continue
        if item.claim_type == "business_identity":
            text = f"It shows a registration number that {item.source_name} gives to another name: “{item.excerpt}”"
            found.append(Mismatch("number_of_another_firm", True, text, [item.id]))
        else:
            sure = item.grounding == "grounded"
            text = f"{item.source_name} says: “{item.excerpt}”"
            if not sure:
                text += " It may be about another business with the same name."
            found.append(Mismatch("closed_or_barred", sure, text, [item.id]))
    for doubt in dict.fromkeys(subject.doubts):  # Two look-alike records can carry the same name.
        if doubt.rule == "different_registrations":
            text = f"“{doubt.name}” looks like the same business but has a different registration number."
            found.append(Mismatch("possible_duplicate", True, text))
        else:
            text = f"“{doubt.name}” may be the same business. A person has not decided yet."
            found.append(Mismatch("possible_duplicate", False, text))
    return found


def _status(trust: Sequence[Line], counted: Sequence[Item], mismatches: Sequence[Mismatch]) -> tuple[Status, str]:
    by, limits = {line.dimension: line for line in trust}, rules().status
    score = sum(line.points for line in trust)
    if material := [m for m in mismatches if m.material]:
        return "needs_review", material[0].description
    if not by["identity"].points:
        return "insufficient_evidence", by["identity"].reason
    if not by["solar"].points:
        return "insufficient_evidence", by["solar"].reason
    lacking = []
    if score < limits["verified"]:
        lacking.append(f"the trust score is below {limits['verified']}")
    if by["identity"].points < limits["verified_identity"]:
        lacking.append("only one publisher establishes its identity")
    if by["solar"].points < limits["verified_solar"]:
        lacking.append("no source states that it installs solar systems")
    if not any(i.authenticity in ("official", "first_party") for i in counted):
        lacking.append("there is no official source or company website")
    if by["recency"].band in ("older", "undated"):
        lacking.append("nothing is dated within the last 3 years")
    if not lacking:
        return "verified", "Identity, solar work and location are supported, and nothing contradicts them."
    if score >= limits["partially_verified"]:
        return "partially_verified", f"Not fully verified because {_joined(lacking)}."
    return "insufficient_evidence", f"The trust score is below {limits['partially_verified']}."


def _missing(trust: Sequence[Line], counted: Sequence[Item]) -> list[str]:
    by, missing = {line.dimension: line for line in trust}, []
    if by["identity"].band != "official":
        missing.append("An official registration that names this business")
    if by["solar"].band in ("related", "none"):
        missing.append("A source that states it installs solar systems")
    if by["location"].band != "based_in":
        missing.append("An address in Warangal or Hanamkonda")
    if by["recency"].band in ("older", "undated"):
        missing.append("A source dated within the last 3 years")
    if by["corroboration"].band in ("single", "none"):
        missing.append("A second, independent source")
    if by["operations"].band in ("historical", "none"):
        missing.append("A dated sign of recent work")
    if not capabilities(counted)["maintain"]:
        missing.append("Whether it maintains systems after installing them")
    return missing


def _summary(name: str, trust: Sequence[Line], counted: Sequence[Item]) -> str:
    if not counted:
        return f"No usable evidence about {name} was found."
    publishers = len({i.family for i in counted})
    by = {line.dimension: line for line in trust}
    sources = "1 publisher" if publishers == 1 else f"{publishers} publishers"
    return f"{name} is described by {sources}. {by['identity'].reason} {by['solar'].reason} {by['location'].reason}"


def _recommendation(status: Status, trust: Sequence[Line], mismatches: Sequence[Mismatch]) -> str:
    if status == "needs_review":
        return "A person should settle the mismatch before this business is contacted."
    if status == "verified":
        return "Ready to be considered for a campaign."
    if status == "insufficient_evidence":
        return "Do not contact it on this evidence alone. Look for the missing items first."
    if any(m.kind == "possible_duplicate" for m in mismatches):
        return "Decide on the possible duplicate first: joining the records may add the missing evidence."
    weakest = min(trust, key=lambda line: line.points / line.maximum)
    return f"Usable with care. The weakest point is {_WEAKEST[weakest.dimension]}."


_WEAKEST = {
    "identity": "who the business is",
    "solar": "what solar work it does",
    "location": "where it works",
    "recency": "how old the sources are",
    "corroboration": "that few sources agree independently",
    "operations": "whether it is active now",
}


def _publishers(items: Iterable[Item]) -> str:
    """One name for each, so that three lists of one register do not look like three publishers."""
    first: dict[str, Item] = {}
    for item in items:
        first.setdefault(item.family, item)
    return _names(first.values())


def _names(items: Iterable[Item]) -> str:
    names = list(dict.fromkeys(i.source_name for i in items))
    return _joined(names if len(names) < 4 else [*names[:2], f"{len(names) - 2} more"])


def _joined(parts: Sequence[str]) -> str:
    return " and ".join([", ".join(parts[:-1]), parts[-1]]) if len(parts) > 1 else "".join(parts)
