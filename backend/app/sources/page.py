"""Turns HTML into plain text, a date and links to pages worth reading next."""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from app.services.redaction import RedactedDocument, redact_document, safe_url
from app.sources.fetcher import Fetched
from app.sources.publishers import host_of, registrable_domain

MAX_TEXT = 40_000
_MIN_TEXT = 200
_DATE_KEYS = ("article:published_time", "article:modified_time", "og:updated_time", "datepublished", "date")
# Pages of a company site that usually say where it works and what it does.
_USEFUL = [re.compile(p, re.I) for p in (r"contact|reach", r"about|company|who-we", r"location|service|branch")]
_BLOCKS = ["p", "div", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "footer", "address"]


@dataclass(frozen=True)
class Page:
    document: RedactedDocument
    published: datetime | None
    links: list[str]

    @property
    def is_empty(self) -> bool:
        """Most often a site that only works with JavaScript."""
        return len(self.document.text) < _MIN_TEXT


def read_page(fetched: Fetched) -> Page:
    soup = BeautifulSoup(fetched.body, "html.parser", from_encoding=fetched.encoding)
    published = _published(soup)
    links = _useful_links(soup, fetched.url)
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    for tag in soup(["title", "script", "style", "noscript", "template", "svg", "iframe", "form", "select"]):
        tag.decompose()
    for tag in soup.find_all(_BLOCKS):
        tag.insert_after("\n")
    text = tidy(soup.get_text(" "))[:MAX_TEXT]
    return Page(redact_document(url=fetched.url, title=title[:300], text=text), published, links)


def tidy(text: str) -> str:
    """One line per block, without blank lines or immediate repeats."""
    lines: list[str] = []
    for raw in text.splitlines():
        line = " ".join(raw.split())
        if line and (not lines or line != lines[-1]):
            lines.append(line)
    return "\n".join(lines)


def _useful_links(soup: BeautifulSoup, base: str) -> list[str]:
    site = registrable_domain(host_of(base))
    found: dict[int, str] = {}
    for anchor in soup.find_all("a", href=True):
        url = safe_url(urljoin(base, str(anchor["href"])))
        if url is None or registrable_domain(host_of(url)) != site or url.rstrip("/") == base.rstrip("/"):
            continue
        described = f"{url.rsplit('/', 2)[-2:]} {anchor.get_text(' ', strip=True)[:40]}"
        for rank, pattern in enumerate(_USEFUL):
            if rank not in found and pattern.search(described) and not url.endswith((".pdf", ".jpg", ".png")):
                found[rank] = url
                break
    return list(dict.fromkeys(found[rank] for rank in sorted(found)))


def _published(soup: BeautifulSoup) -> datetime | None:
    """A date the page states about itself. The day we read it is never used."""
    stated: dict[str, str] = {}
    for meta in soup.find_all("meta"):
        key = str(meta.get("property") or meta.get("name") or meta.get("itemprop") or "").lower()
        if key in _DATE_KEYS and meta.get("content"):
            stated.setdefault(key, str(meta["content"]))
    for script in soup.find_all("script", type="application/ld+json"):
        found = re.search(r'"date(?:Modified|Published)"\s*:\s*("[^"]{8,40}")', script.string or "")
        if found:
            stated.setdefault("datepublished", json.loads(found.group(1)))
    moment = soup.find("time", datetime=True)
    if isinstance(moment, Tag):
        stated.setdefault("date", str(moment["datetime"]))
    for key in _DATE_KEYS:
        if key in stated and (parsed := parse_date(stated[key])):
            return parsed
    return None


def parse_date(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    parsed = parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return parsed if datetime(2000, 1, 1, tzinfo=UTC) < parsed <= datetime.now(UTC) else None
