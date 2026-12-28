"""Removes contact details and personal identifiers from public source text.

Runs in memory straight after download, before anything is stored, logged or sent
to a model. RedactedDocument can only be created here, and storage and model code
accept nothing else, so skipping this step is a type error and a runtime error.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit, urlunsplit

_SEP = r"[\s.\-]"
# Not \b: an underscore next to a number must not hide it. The database check works the same way.
_ALONE = r"(?<![0-9A-Za-z])"

# Order matters: longer identifiers go first so that a PAN inside a GSTIN, or a
# phone number inside a link, is not left half removed.
_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "contact_link",
        re.compile(r"(?i)\b(?:tel:|mailto:|sms:|whatsapp:|(?:https?://)?(?:wa\.me|(?:api|web)\.whatsapp\.com)/)\S+"),
        "[contact link removed]",
    ),
    ("email", re.compile(r"(?i)[a-z0-9._%+\-]+@[a-z0-9\-]+(?:\.[a-z0-9\-]+)*\.[a-z]{2,}"), "[email removed]"),
    (
        "email",
        re.compile(
            r"(?i)\b[a-z0-9._%+\-]+\s*[\[\(\{]\s*at\s*[\]\)\}]\s*[a-z0-9\-]+"
            r"(?:\s*(?:[\[\(\{]\s*dot\s*[\]\)\}]|\.)\s*[a-z0-9\-]+)+"
        ),
        "[email removed]",
    ),
    ("payment_id", re.compile(r"(?i)\b[a-z0-9.\-_]{2,}@[a-z]{2,}\b"), "[payment id removed]"),
    ("gstin", re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b"), "[tax id removed]"),
    ("pan", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "[tax id removed]"),
    ("aadhaar", re.compile(r"(?<![\w.])[2-9]\d{3}[ \-]?\d{4}[ \-]?\d{4}(?!\w)"), "[id removed]"),
    (
        "phone",
        re.compile(rf"{_ALONE}(?:\(?\+?91\)?{_SEP}*|0)?[6-9](?:{_SEP}?\d){{9}}(?![0-9A-Za-z])"),
        "[phone removed]",
    ),
    ("phone", re.compile(rf"(?<!\w)1[89]00(?:{_SEP}?\d){{6,7}}(?!\w)"), "[phone removed]"),
    (
        "phone",
        re.compile(rf"(?<!\w)(?:\+?91{_SEP}*\(?\d{{2,4}}|\(?0\d{{2,4}})\)?{_SEP}*\d{{3,4}}{_SEP}?\d{{3,4}}(?!\w)"),
        "[phone removed]",
    ),
    (
        "person_name",
        re.compile(
            r"\b((?i:contact\s+(?:person|name)|proprietor|prop\.|proprietrix|owner|founder|co-founder|"
            r"director|managing\s+(?:partner|director)|ceo)\s*[:\-\u2013]\s*)"
            r"(?:(?i:mr|mrs|ms|dr|sri|shri|smt)\.?\s*)?[A-Z][\w.]*(?:[ \t]+[A-Z][\w.]*){0,3}"
        ),
        r"\1[name removed]",
    ),
    (
        # "Name: Mr. A. Kumar". Sri and M/s are left alone because they start many business names,
        # unless a label shows that a person follows.
        "person_name",
        re.compile(
            r"(?:\b(?i:name)\s*[:\-\u2013]\s*(?:Mr|Mrs|Ms|Miss|Dr|Sri|Shri|Smt)\b|\b(?:Mr|Mrs|Miss|Smt)\b)\.?\s*"
            r"[A-Z][\w.]*(?:[ \t]+[A-Z][\w.]*){0,3}"
        ),
        "[name removed]",
    ),
]

# Control characters, halves of broken characters and invisible marks. PostgreSQL refuses some of them,
# and any of them could split a phone number so that no pattern finds it. The joiners that Telugu needs stay.
_UNSEEN = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\u00ad\u200b\u2060\ufeff]")
_URL_PHONE = re.compile(r"(?<!\d)(?:91)?[6-9]\d{4}[.\-]?\d{5}(?!\d)")
_CONTACT_HOSTS = {"wa.me", "api.whatsapp.com", "web.whatsapp.com"}


def redact_text(text: str) -> tuple[str, dict[str, int]]:
    """Return the cleaned text and how many of each kind were removed."""
    text = _UNSEEN.sub("", text)
    counts: Counter[str] = Counter()
    for kind, pattern, replacement in _PATTERNS:
        text, found = pattern.subn(replacement, text)
        if found:
            counts[kind] += found
    return text, dict(counts)


def clean(text: str) -> str:
    return redact_text(text)[0]


def redact_value(value: Any) -> Any:
    """Redact every string inside a JSON-like value."""
    if isinstance(value, str):
        return clean(value)
    if isinstance(value, dict):
        return {clean(str(k)): redact_value(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [redact_value(v) for v in value]
    return value


def safe_url(url: str) -> str | None:
    """Canonical http(s) URL without query, fragment or credentials.

    Returns None for a link that is itself a contact detail.
    """
    try:
        parts = urlsplit(url.strip())
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"} or not host or host in _CONTACT_HOSTS:
        return None
    netloc = f"{host}:{port}" if port and port not in {80, 443} else host
    canonical = urlunsplit((parts.scheme, netloc, parts.path or "/", "", ""))
    if _URL_PHONE.search(canonical) or "@" in canonical:
        return None
    return canonical


_CREATED_BY_REDACTOR = object()


@dataclass(frozen=True, slots=True)
class RedactedDocument:
    """Source text that is safe to store, log and send to a model."""

    url: str
    title: str
    text: str
    redactions: dict[str, int] = field(default_factory=dict)
    _origin: object = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._origin is not _CREATED_BY_REDACTOR:
            raise TypeError("RedactedDocument is only created by redact_document()")


def redact_document(*, url: str, title: str, text: str) -> RedactedDocument:
    canonical = safe_url(url)
    if canonical is None:
        raise ValueError("source URL is not a public web page")
    clean_title, title_counts = redact_text(title)
    clean_text, text_counts = redact_text(text)
    return RedactedDocument(
        url=canonical,
        title=clean_title,
        text=clean_text,
        redactions=dict(Counter(title_counts) + Counter(text_counts)),
        _origin=_CREATED_BY_REDACTOR,
    )
