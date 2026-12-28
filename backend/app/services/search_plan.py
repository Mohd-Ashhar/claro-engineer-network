"""Decides which search queries are worth running."""

import re

from rapidfuzz import fuzz

from app.graph.contracts import MAX_QUERIES, PlannedQuery
from app.services.geography import geography
from app.services.redaction import redact_text

_SAME_SEARCH = 88
_PADDING = re.compile(r"\b(?:best|top|good|leading|reliable|near|nearby|in|at|for|the|and|of|me|list)\b")


def _key(query: str) -> str:
    words = re.sub(r"[^\w ]", " ", query.lower())
    return " ".join(sorted(_PADDING.sub(" ", words).split()))


def _names_the_area(query: PlannedQuery) -> bool:
    area = geography()
    places = list(area.places)
    if query.category == "government_empanelled":
        places += [area.state.lower()]
    return any(re.search(rf"\b{re.escape(p)}\b", query.query.lower()) for p in places)


def select_queries(drafted: list[PlannedQuery]) -> tuple[list[PlannedQuery], dict[str, int]]:
    """Keep queries that name the area, hold no contact details and differ from the ones before them."""
    kept: list[PlannedQuery] = []
    keys: list[str] = []
    removed = {"outside_area": 0, "contact_details": 0, "too_similar": 0, "over_limit": 0}
    for item in drafted:
        text = " ".join(item.query.split())[:200]
        key = _key(text)
        if redact_text(text)[1]:
            removed["contact_details"] += 1
        elif not key or not _names_the_area(item):
            removed["outside_area"] += 1
        elif any(fuzz.ratio(key, other) >= _SAME_SEARCH for other in keys):
            removed["too_similar"] += 1
        elif len(kept) >= MAX_QUERIES:
            removed["over_limit"] += 1
        else:
            kept.append(item.model_copy(update={"query": text, "reason": redact_text(item.reason)[0][:300]}))
            keys.append(key)
    return kept, {reason: count for reason, count in removed.items() if count}
