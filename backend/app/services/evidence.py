"""Three separate judgments about a piece of evidence. They are never averaged.

Authenticity: is the source really who it claims to be?
Grounding: does the stored text actually say this?
Freshness: how old is the information?
"""

import re
from dataclasses import dataclass
from datetime import date
from typing import Literal

from app.models import SourceDocument
from app.services.entity_resolution import address_carries_name
from app.sources.publishers import host_of, is_shared_host

ClaimType = Literal[
    "business_identity",
    "solar_services",
    "geographic_presence",
    "vendor_empanelment",
    "operational_activity",
    "experience",
]
Grounding = Literal["grounded", "partial"]
MAX_EXCERPT = 600


@dataclass(frozen=True)
class Claim:
    """A statement about a business with the words that support it."""

    type: ClaimType
    value: dict[str, str | list[str]]
    excerpt: str
    grounding: Grounding
    grounding_basis: str
    status: Literal["supports", "contradicts"] = "supports"
    # When what it says happened, if that differs from the date of the page. "none" means no date is known.
    dated: date | None = None
    date_basis: str | None = None


def find_excerpt(quoted: str, text: str) -> str | None:
    """The passage as it stands in the text, or None if the text does not contain it.

    Only spacing and letter case may differ from the quotation.
    """
    words = quoted.split()
    if not words:
        return None
    found = re.search(r"\s+".join(re.escape(w) for w in words), text, re.IGNORECASE)
    return " ".join(found.group().split())[:MAX_EXCERPT] if found else None


def passage_around(needle: str, text: str, reach: int = 80) -> str | None:
    """The line that contains the needle, shortened to whole words around it."""
    found = (
        re.search(r"\s+".join(re.escape(w) for w in needle.split()), text, re.IGNORECASE) if needle.split() else None
    )
    if not found:
        return None
    start = text.rfind("\n", 0, found.start()) + 1
    end = text.find("\n", found.end())
    end = len(text) if end < 0 else end
    if found.start() - start > reach:
        start = text.find(" ", found.start() - reach) + 1
    if end - found.end() > reach:
        end = text.rfind(" ", found.end(), found.end() + reach)
        end = found.end() if end < 0 else end
    return " ".join(text[min(start, found.start()) : end].split())


def authenticity(source: SourceDocument, *, owner: str | None) -> tuple[str, str]:
    """Judged from how we got the text and who runs the site, never from what the text says about itself."""
    if source.access_mode != "fetched":
        return "unverified", "Only the search engine's summary was available. The page itself was not read."
    if source.source_type == "official_register":
        return "official", f"Read directly from {source.source_name}."
    if source.source_type == "company_website" and owner:
        host = host_of(source.source_url)
        if is_shared_host(host):
            return "unverified", "The page carries the business's name, but anyone can publish on this hosting service."
        if address_carries_name(owner, host):
            return "first_party", "Read directly from the business's own website, whose address carries its name."
        # Often a short form of the name, but a copied site would look the same.
        return "first_party", "The site presents itself as this business, but its web address does not carry the name."
    if source.source_type == "news":
        return "independent_media", f"Read directly from {source.source_name}."
    if source.source_type == "directory":
        return "directory", f"Listed by {source.source_name}, which does not check its entries."
    return "unverified", "The publisher of this page could not be established."


def freshness(published: date | None, today: date) -> str:
    if published is None:
        return "undated"
    age = (today - published).days / 365.25
    if age < 1:
        return "under_1_year"
    if age < 2:
        return "1_to_2_years"
    return "2_to_3_years" if age < 3 else "older"
