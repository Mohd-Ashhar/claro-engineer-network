"""Checks what the model read on a page against the page itself.

The model points at passages. Code decides what they prove: a business is kept only
if its name is on the page and a passage connects it with a place in the area.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.graph.contracts import BusinessOnPage, PageReading
from app.models import SourceDocument
from app.services.businesses import FoundBusiness, FoundPlace
from app.services.entity_resolution import address_carries_name, address_key, core_name, normalise_name, pin_code
from app.services.evidence import Claim, Grounding, find_excerpt, passage_around
from app.services.geography import geography
from app.services.redaction import clean
from app.services.solar import mentions_solar
from app.sources.publishers import host_of, is_public_body, is_shared_host
from app.sources.tgredco import ISSUER, REGISTRATION, RegisterRow

MAX_PROMPT_TEXT = 9_000
_OPENING = 3_500
_CIN = re.compile(r"\b[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b")
_LLPIN = re.compile(r"\bLLPIN\W{0,4}([A-Z]{3}-\d{4})\b")
# What an address or a statement of location contains and a page title does not.
LOCATION_CLUE = re.compile(
    r"\b506\s?\d{3}\b|\d-\d|\b(?:h\.?\s?no|d\.?\s?no|door|plot|flat|shop|floor|address|office|branch|headquarter\w*|"
    r"located|based|situated|road|street|nagar|colony|cross ?roads?|chowrasta|opp|beside|near|"
    r"behind|complex|building|landmark)\b",
    re.IGNORECASE,
)


# Words that make a sentence about a place a statement about working there.
_SERVICE_CLUE = re.compile(
    r"\b(?:serv\w+|cover\w*|install\w*|across|offer\w*|provid\w+|works?|working|project\w*|deliver\w*|suppl\w+|dealer\w*|"
    r"compan\w+|contractor\w*)\b",
    re.IGNORECASE,
)
_NEAR_NAME = 300


@dataclass(frozen=True)
class Checked:
    businesses: list[FoundBusiness]
    # Why other businesses in the reading were left out.
    dropped: dict[str, int]


def relevant_part(text: str, names: Sequence[str] = ()) -> str:
    """The start of a long page and every part that names the area or the firm. Keeps the prompt small."""
    if len(text) <= MAX_PROMPT_TEXT:
        return text
    lines = text.split("\n")
    keep: set[int] = set()
    size = 0
    for index, line in enumerate(lines):
        if size > _OPENING:
            break
        keep.add(index)
        size += len(line)
    area = geography()
    for index, line in enumerate(lines):
        if area.mentions_area(line) or any(name.lower() in line.lower() for name in names):
            near = [i for i in range(index - 3, index + 4) if 0 <= i < len(lines) and i not in keep]
            size += sum(len(lines[i]) for i in near)
            if size > MAX_PROMPT_TEXT:
                break
            keep.update(near)
    return "\n".join(lines[i][:2_000] for i in sorted(keep))


def worth_reading(sources: Sequence[SourceDocument]) -> bool:
    """Text that never names the area or solar work cannot yield a business, so no model call is made."""
    texts = [s.content_text or "" for s in sources]
    return any(geography().mentions_area(t) for t in texts) and any(mentions_solar(t) for t in texts)


def check_reading(reading: PageReading, sources: Sequence[SourceDocument]) -> Checked:
    owners = [b for b in reading.businesses if b.owns_this_site and _runs_site(b.name, sources)]
    found, dropped = [], {"name_not_on_page": 0, "public_body": 0, "area_not_shown": 0, "solar_work_not_shown": 0}
    seen: set[str] = set()
    for item in reading.businesses:
        # Two firms cannot both own a site, so then neither claim is used.
        result = _check(item, sources, is_owner=len(owners) == 1 and item is owners[0])
        if isinstance(result, str):
            dropped[result] += 1
        elif normalise_name(result.name) not in seen:
            seen.add(normalise_name(result.name))
            found.append(result)
    return Checked(found, {reason: count for reason, count in dropped.items() if count})


def _check(item: BusinessOnPage, sources: Sequence[SourceDocument], *, is_owner: bool) -> FoundBusiness | str:
    name = clean(" ".join(item.name.split())).strip(" .,-|")
    named_in = [(s, p) for s in sources if (p := passage_around(name, s.content_text or ""))] if len(name) > 2 else []
    if not named_in or not normalise_name(name):
        return "name_not_on_page"
    if is_public_body(name):
        return "public_body"

    # The clearest passage for each place.
    places: dict[FoundPlace, tuple[Claim, SourceDocument]] = {}
    for place in item.places:
        for source in sources:
            excerpt = find_excerpt(place.excerpt, source.content_text or "")
            where = excerpt and (geography().named(place.place, excerpt) or geography().locate(excerpt))
            if not excerpt or not where:
                continue
            is_office = place.relation == "has_office" and LOCATION_CLUE.search(excerpt) is not None
            pin = pin_code(excerpt) if is_office else None
            in_area_pin = pin if pin and pin.startswith("506") else None
            spot = FoundPlace(
                town=where.town,
                district=where.district,
                location_type="unknown" if is_office else "service_area",
                pin=in_area_pin,
                address_key=address_key(excerpt) if in_area_pin else None,
            )
            value: dict[str, str | list[str]] = {
                "town": where.town,
                "district": where.district,
                "relation": "has an office in" if is_office else "serves",
            }
            claim = _place_claim(value, excerpt, name, source, is_office, is_owner)
            if spot not in places or (places[spot][0].grounding == "partial" and claim.grounding == "grounded"):
                places[spot] = (claim, source)
            break
    if not places:
        return "area_not_shown"

    claims = list(places.values())
    services_shown = False
    if item.services_excerpt:
        for source in sources:
            if excerpt := find_excerpt(item.services_excerpt, source.content_text or ""):
                # "Orbit Solar, Main Road" says what the firm is called, not what it does.
                services_shown = mentions_solar(re.sub(re.escape(name), " ", excerpt, flags=re.IGNORECASE))
                claims.append((_services_claim(item, excerpt, services_shown), source))
                break
    listed_as_solar = any(mentions_solar(str(s.extracted_content.get("title", ""))) for s, _ in named_in)
    if not (services_shown or mentions_solar(name) or listed_as_solar):
        return "solar_work_not_shown"

    best, passage = _naming(name, claims, named_in)
    basis = "The excerpt is on the page word for word and contains the name."
    claims.insert(0, (Claim("business_identity", {"name": name}, passage, "grounded", basis), best))
    host = host_of(best.source_url)
    return FoundBusiness(
        source_key=f"site:{best.publisher_family}" if is_owner else f"page:{best.canonical_url}",
        name=name,
        places=list(places),
        claims=claims,
        discovered_via=_found_through(best, is_owner),
        business_type=item.business_type,
        services=list(dict.fromkeys(item.services)),
        website_url=f"https://{host}/" if is_owner else None,
        owns_source=is_owner,
        identifiers=_identifiers(sources, best.publisher_family, host) if is_owner else [],
    )


def _naming(
    name: str, claims: list[tuple[Claim, SourceDocument]], named_in: list[tuple[SourceDocument, str]]
) -> tuple[SourceDocument, str]:
    """The passage that names the business most clearly. A page that was read beats a search summary."""
    # First choice: the page title. Then a passage already quoted. Then the words around the name.
    options = [(s, t) for s, _ in named_in if find_excerpt(name, t := str(s.extracted_content.get("title", "")))]
    options += [(s, c.excerpt) for c, s in claims if find_excerpt(name, c.excerpt)]
    options += named_in
    return next((o for o in options if o[0].access_mode == "fetched"), options[0])


def _place_claim(
    value: dict[str, str | list[str]], excerpt: str, name: str, source: SourceDocument, is_office: bool, is_owner: bool
) -> Claim:
    def claim(grounding: Grounding, basis: str) -> Claim:
        return Claim(
            "geographic_presence", value, excerpt, grounding, f"The excerpt is on the page word for word {basis}"
        )

    if not is_owner and not is_near(name, excerpt, source.content_text or ""):
        return claim("partial", "but the page does not clearly connect it with this business.")
    if not (is_office or says_work_there(excerpt, name)):
        return claim("partial", "but only names the place, not what the business does there.")
    return claim("grounded", "and names the place.")


def says_work_there(excerpt: str, name: str) -> bool:
    """A place name alone, for example in a menu, does not show that the business works there."""
    return bool(mentions_solar(excerpt) or _SERVICE_CLUE.search(excerpt) or find_excerpt(name, excerpt))


def is_near(name: str, excerpt: str, text: str) -> bool:
    plain, wanted, quoted = " ".join(text.split()).lower(), " ".join(name.split()).lower(), excerpt.lower()
    if wanted in quoted:
        return True
    at = plain.find(quoted)
    return at >= 0 and wanted in plain[max(0, at - _NEAR_NAME) : at + len(quoted) + _NEAR_NAME]


def _services_claim(item: BusinessOnPage, excerpt: str, names_solar: bool) -> Claim:
    if names_solar:
        basis = "The excerpt is on the page word for word and names solar work."
        return Claim("solar_services", {"services": list(item.services)}, excerpt, "grounded", basis)
    basis = "The excerpt is on the page word for word but does not name solar work itself."
    return Claim("solar_services", {"services": list(item.services)}, excerpt, "partial", basis)


def _runs_site(name: str, sources: Sequence[SourceDocument]) -> bool:
    """The site's address or a page title has to carry the name. The model's word is not enough."""
    if publisher_known(sources):
        return False
    if address_carries_name(name, host_of(sources[0].source_url)):
        return True
    titles = " ".join(str(s.extracted_content.get("title", "")) for s in sources)
    return find_excerpt(core_name(name) or name, titles) is not None


def publisher_known(sources: Sequence[SourceDocument]) -> bool:
    return any(s.source_type not in ("other", "company_website") for s in sources)


def _found_through(source: SourceDocument, is_owner: bool) -> str:
    if source.access_mode != "fetched":
        return "search_snippet"
    return "company_website" if is_owner else source.source_type


def _identifiers(sources: Sequence[SourceDocument], family: str, host: str) -> list[tuple[str, str, str]]:
    """Numbers and the domain that belong to the owner of a site."""
    text = "\n".join(s.content_text or "" for s in sources)
    found = [] if is_shared_host(host) else [("web", "web_domain", family)]
    for issuer, kind, pattern in (
        ("mca", "cin", _CIN),
        ("mca", "llpin", _LLPIN),
        (ISSUER, "tgredco_registration", REGISTRATION),
    ):
        values = {v.replace(" ", "") for v in pattern.findall(text)}
        if len(values) == 1:  # Two different numbers on one site: we cannot tell whose they are.
            found.append((issuer, kind, values.pop()))
    return found


def register_findings(source: SourceDocument) -> list[FoundBusiness]:
    """Rows of an official register. No model is involved."""
    category = source.extracted_content.get("category")
    basis = f"Copied from the supplier's row in {source.source_name}."
    found = []
    for row in source.extracted_content.get("rows", []):
        number = row["registration"]
        line = RegisterRow(**row).line
        listed: dict[str, str | list[str]] = {"list": source.source_name}
        if number:
            listed["registration"] = number
        claims = [
            Claim("business_identity", {"name": row["name"]}, line, "grounded", basis),
            Claim(
                "geographic_presence",
                {"town": row["town"], "district": row["district"], "relation": "has an office in"},
                line,
                "grounded",
                basis,
            ),
            Claim("vendor_empanelment", listed, line, "grounded", basis),
        ]
        if category:
            stated = f"The list states its category: {category}."
            claims.append(Claim("solar_services", {"services": ["rooftop_installation"]}, line, "grounded", stated))
        found.append(
            FoundBusiness(
                source_key=f"register:{ISSUER}:{number or 'surya-ghar'}",
                name=row["name"],
                places=[
                    FoundPlace(row["town"], row["district"], "registered_office", row["pin"], row["address_key"]),
                ],
                claims=[(c, source) for c in claims],
                discovered_via="official_register",
                services=["rooftop_installation"] if category else [],
                identifiers=[(ISSUER, "tgredco_registration", number)] if number else [],
            )
        )
    return found
