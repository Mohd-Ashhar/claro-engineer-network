"""Recognises text about solar work without asking a model."""

import re

_SOLAR = re.compile(r"\bsolar\w*|\bphotovoltaic|\bsurya ghar\b|సోలార్|సౌర", re.IGNORECASE)


def mentions_solar(text: str) -> bool:
    return _SOLAR.search(text) is not None
