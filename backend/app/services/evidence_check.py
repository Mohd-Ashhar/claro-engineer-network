"""Decides what the passages found during the in-depth check prove about one business.

The model says which sources seem to be about the business and quotes them. Code decides:
a passage earns points only if it is in the stored text and something firm, such as a
registration number or an address, ties the source to this business. A matching name and
town alone is shown as a possible match and earns nothing.
"""

import re
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from rapidfuzz import fuzz

from app.graph.contracts import EvidenceReading, Finding
from app.models import SourceDocument
from app.services.entity_resolution import (
    SAME_NAME,
    SIMILAR_NAME,
    address_carries_name,
    address_keys_in,
    core_name,
    name_similarity,
    normalise_name,
)
from app.services.evidence import Claim, ClaimType, find_excerpt, passage_around
from app.services.extraction import LOCATION_CLUE, is_near, says_work_there
from app.services.geography import geography
from app.services.solar import mentions_solar
from app.sources.publishers import host_of

_CLOSED = re.compile(
    r"\bpermanently closed\b|\bshut ?down\b|\bceased\b|\bout of business\b|\bstruck[- ]?off\b|\bdissolved\b|"
    r"\bliquidat\w+|\bblack-?listed\b|\bdebarred\b|\bde-?empanell?ed\b",
    re.I,
)
_FOUNDED = re.compile(
    r"\bsince\b|\bestablish\w*|\bestd\b|\bfounded\b|\bincorporated\b|©|\bcopyright\b|\ball rights\b", re.I
)
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = (
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
    r"(?:uary|ruary|ch|il|e|y|ust|t(?:ember)?|ober|ember)?\b"
)
_STATED = re.compile(rf"(?:{_MONTH}[.,]?\s+(?:\d{{1,2}},?\s+)?)?\b(20[0-3]\d)\b", re.I)
_ON_PAGE = "The excerpt is on the page word for word."


@dataclass(frozen=True)
class Firm:
    """What was known about a business before the check."""

    id: UUID
    names: Sequence[str]
    places: Sequence[tuple[str, str, str]] = ()  # (town, district, location type)
    registrations: frozenset[str] = frozenset()
    domains: frozenset[str] = frozenset()
    address_keys: frozenset[str] = frozenset()
    # Sources that led to the record in the first place.
    found_on: frozenset[UUID] = frozenset()
    officially_listed: bool = False
    # What is already proven by each of those sources, in plain words.
    recorded: Mapping[UUID, Sequence[str]] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.names[0]


@dataclass
class Checked:
    claims: list[tuple[Claim, SourceDocument]] = field(default_factory=list)
    # The firm's own website, if the check found one that was not known.
    website: SourceDocument | None = None
    dropped: Counter[str] = field(default_factory=Counter)


@dataclass(frozen=True)
class Link:
    """Why a source is taken to be about this business."""

    proven: bool
    basis: str


def mentions_firm(firm: Firm, text: str) -> bool:
    """Whether a search result is worth a look. Says nothing about which firm it is."""
    plain = normalise_name(text)
    for name in map(normalise_name, firm.names):
        if name in plain or (len(name) >= 8 and fuzz.partial_ratio(name, plain) >= 90):
            return True
    return False


def same_name(firm: Firm, name: str) -> bool:
    return bool(core_name(name)) and any(name_similarity(name, known) >= SAME_NAME for known in firm.names)


def link_to(firm: Firm, source: SourceDocument, name: str) -> Link | None:
    text = source.content_text or ""
    if source.id in firm.found_on:
        return Link(True, "The business was first found in this source.")
    if source.publisher_family in firm.domains:
        return Link(True, "The page is on the business's own website.")
    unspaced = "".join(text.split()).upper()
    for number in sorted(firm.registrations):
        if number in unspaced:
            return Link(True, f"The page gives the same registration number, {number}.")
    for domain in sorted(firm.domains):
        if re.search(rf"(?<![\w-]){re.escape(domain)}\b", text, re.I):
            return Link(True, f"The page gives the business's own web address, {domain}.")
    if firm.address_keys & address_keys_in(text):
        return Link(True, "The page gives the same door number and PIN code.")
    if any(geography().locate(part) for part in _around(name, text)):
        return Link(False, "The name and the area match, but nothing proves that it is the same business.")
    return None


def _around(name: str, text: str, reach: int = 300) -> Iterator[str]:
    """The title and the words near each mention of the name. The first is often only in a menu."""
    yield text.split("\n", 1)[0]
    plain = " ".join(text.split())
    for found in re.finditer(re.escape(" ".join(name.split())), plain, re.IGNORECASE):
        yield plain[max(0, found.start() - reach) : found.end() + reach]


def check_findings(reading: EvidenceReading, firm: Firm, sources: Mapping[int, SourceDocument]) -> Checked:
    checked = Checked()
    accepted: dict[int, tuple[str, Link]] = {}
    for match in reading.same_business:
        source = sources.get(match.source)
        if source is None or match.source in accepted:
            continue
        text = source.content_text or ""
        name = find_excerpt(match.name_on_page, text)
        known = source.id in firm.found_on or source.publisher_family in firm.domains
        if not name or not (known or same_name(firm, name)):
            checked.dropped["other_name"] += 1
        elif link := link_to(firm, source, name):
            accepted[match.source] = (name, link)
        else:
            checked.dropped["not_the_same_place"] += 1

    # One publisher establishes the name once, best with a page that was read.
    named = {s.publisher_family for s in sources.values() if s.id in firm.found_on}
    for number in sorted(accepted, key=lambda n: (sources[n].access_mode != "fetched", n)):
        (name, link), source = accepted[number], sources[number]
        if link.proven and _is_new_website(firm, name, source):
            checked.website = checked.website or source
        passage = passage_around(name, source.content_text or "")
        if passage and source.publisher_family not in named:
            named.add(source.publisher_family)
            checked.claims.append((_claim("business_identity", {"name": name}, passage, link), source))
    seen = set()
    for finding in reading.findings:
        if finding.source not in accepted:
            checked.dropped["source_not_accepted"] += 1
            continue
        name, link = accepted[finding.source]
        source = sources[finding.source]
        result = _check(finding, name, link, source, own=source.publisher_family in firm.domains)
        if isinstance(result, str):
            checked.dropped[result] += 1
        elif (source.id, result.type, result.excerpt) not in seen:
            seen.add((source.id, result.type, result.excerpt))
            checked.claims.append((result, source))
    return checked


def _is_new_website(firm: Firm, name: str, source: SourceDocument) -> bool:
    """A page title is not enough here: profile pages on other sites carry the name too."""
    if source.publisher_family in firm.domains or source.access_mode != "fetched" or source.source_type != "other":
        return False
    return address_carries_name(name, host_of(source.source_url))


def _check(finding: Finding, name: str, link: Link, source: SourceDocument, *, own: bool) -> Claim | str:
    text = source.content_text or ""
    excerpt = find_excerpt(finding.excerpt, text)
    if not excerpt or len(excerpt) < 3:
        return "quote_not_on_page"
    if not own and not (is_near(name, excerpt, text) or name.lower() in text.split("\n", 1)[0].lower()):
        link = Link(False, "The page does not clearly connect the excerpt with this business.")
    match finding.kind:
        case "solar_services":
            shown = mentions_solar(re.sub(re.escape(name), " ", excerpt, flags=re.IGNORECASE))
            if not shown:
                link = Link(False, "The excerpt does not name solar work itself.")
            return _claim("solar_services", {}, excerpt, link)
        case "office" | "service_area":
            place = geography().locate(excerpt)
            if place is None:
                return "place_not_in_area"
            is_office = finding.kind == "office" and LOCATION_CLUE.search(excerpt) is not None
            if not is_office and not says_work_there(excerpt, name):
                link = Link(False, "The excerpt only names the place, not what the business does there.")
            relation = "has an office in" if is_office else "serves"
            value = {"town": place.town, "district": place.district, "relation": relation}
            return _claim("geographic_presence", value, excerpt, link)
        case "recent_work":
            if _FOUNDED.search(excerpt):
                return "not_recent_work"
            stated = stated_date(excerpt, datetime.now(UTC).date())
            # A news article dates what it reports. The date of any other page only says when the page changed.
            dated = stated or (source.published_at if source.source_type == "news" else None)
            basis = "stated_in_text" if stated else source.date_basis if dated else "none"
            return _claim("operational_activity", {}, excerpt, link, dated=_day(dated), date_basis=basis)
        case "experience":
            if not re.search(r"\d", excerpt):
                return "no_number_stated"
            return _claim("experience", {}, excerpt, link)
        case "closed_or_barred":
            if not _CLOSED.search(excerpt):
                return "closure_not_stated"
            return _claim("operational_activity", {}, excerpt, link, status="contradicts")


def _claim(kind: ClaimType, value: dict[str, Any], excerpt: str, link: Link, **more: Any) -> Claim:
    grounding: Any = "grounded" if link.proven else "partial"
    return Claim(kind, value, excerpt, grounding, f"{_ON_PAGE} {link.basis}", **more)


def _day(moment: date | datetime | None) -> date | None:
    return moment.date() if isinstance(moment, datetime) else moment


def stated_date(text: str, today: date) -> date | None:
    """The newest month or year the words give. A year alone counts from its first day."""
    found = [
        date(int(year), _MONTHS.index(month.lower()) + 1 if month else 1, 1) for month, year in _STATED.findall(text)
    ]
    return max((d for d in found if d <= today), default=None)


# --- Official registers -------------------------------------------------------


def check_register(firm: Firm, register: SourceDocument, own_addresses: frozenset[str]) -> list[Claim]:
    """Look up a firm that was not found through the register, for example one based in Hyderabad."""
    claims: list[Claim] = []
    for row in register.extracted_content.get("others", []):
        similarity = max(name_similarity(row["name"], known) for known in firm.names)
        number = row["registration"]
        same_number, same_address = number in firm.registrations, row["address_key"] in own_addresses
        line = f"{row['name']} | Regn. No. {number}"
        if same_number and similarity < SIMILAR_NAME:
            basis = f"The business shows registration number {number}, which the register gives to another name."
            value = {"name": row["name"], "registration": number}
            claims.append(Claim("business_identity", value, line, "grounded", basis, status="contradicts"))
            continue
        if same_number and similarity >= SIMILAR_NAME:
            link = Link(True, f"The register gives registration number {number}, which the business also shows.")
        elif same_address and similarity >= SIMILAR_NAME:
            link = Link(True, "The register gives the same door number and PIN code as the business's website.")
        elif similarity >= SAME_NAME and core_name(row["name"]):
            link = Link(False, "The name matches, but nothing proves that it is the same business.")
        else:
            continue
        listed = {"list": register.source_name, "registration": number}
        claims.append(_register_claim("business_identity", {"name": row["name"]}, line, link))
        claims.append(_register_claim("vendor_empanelment", listed, line, link))
        if category := register.extracted_content.get("category"):
            stated = Link(link.proven, f"The list states its category: {category}. {link.basis}")
            value = {"services": ["rooftop_installation"]}
            claims.append(_register_claim("solar_services", value, line, stated))
    return claims


def _register_claim(kind: ClaimType, value: dict[str, Any], line: str, link: Link) -> Claim:
    return Claim(kind, value, line, "grounded" if link.proven else "partial", link.basis)
