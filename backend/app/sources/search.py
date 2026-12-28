"""Web search. Results are redacted before they leave this module."""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx
import tavily
from tavily import errors

from app.config import Settings
from app.services.redaction import RedactedDocument, redact_document
from app.sources.publishers import ignored_domains, is_ignored

# One basic search costs one credit however many results it returns, up to 20.
_MAX_RESULTS = 20


@dataclass(frozen=True)
class SearchResults:
    hits: list[RedactedDocument]
    credits: int


class SearchError(Exception):
    def __init__(self, message: str, *, fatal: bool = False) -> None:
        super().__init__(message)
        # Every other search would fail the same way.
        self.fatal = fatal


class SearchProvider(Protocol):
    name: str

    async def search(self, query: str) -> SearchResults: ...


class TavilySearch:
    name = "tavily"

    def __init__(self, settings: Settings, client: Any = None) -> None:
        key = settings.tavily_api_key.get_secret_value() if settings.tavily_api_key else ""
        self._client = client or (tavily.AsyncTavilyClient(api_key=key) if key else None)

    async def search(self, query: str) -> SearchResults:
        if self._client is None:
            raise SearchError("TAVILY_API_KEY is not set. Add it to .env and restart the worker.", fatal=True)
        try:
            reply = await self._client.search(
                query,
                search_depth="basic",
                max_results=_MAX_RESULTS,
                country="india",
                exclude_domains=ignored_domains(),
                include_usage=True,
                timeout=30,
            )
        except (errors.InvalidAPIKeyError, errors.MissingAPIKeyError) as exc:
            raise SearchError("Tavily rejected the API key. Check it in .env.", fatal=True) from exc
        except (errors.UsageLimitExceededError, errors.ForbiddenError) as exc:
            raise SearchError("The Tavily search allowance is used up for now.", fatal=True) from exc
        except (errors.TimeoutError, errors.BadRequestError, httpx.HTTPError) as exc:
            raise SearchError("The search service did not answer this query.") from exc
        return SearchResults(hits=_hits(reply.get("results", [])), credits=reply.get("usage", {}).get("credits", 1))


def _hits(results: Sequence[dict[str, Any]]) -> list[RedactedDocument]:
    hits = []
    for item in results:
        url = item.get("url") or ""
        if is_ignored(url):
            continue
        try:
            hits.append(redact_document(url=url, title=item.get("title") or "", text=item.get("content") or ""))
        except ValueError:
            continue  # The link itself is a contact detail.
    return hits


class SavedSearch:
    """For development: repeats of a query are answered from disk and cost nothing."""

    def __init__(self, inner: SearchProvider, folder: Path) -> None:
        self._inner, self._folder = inner, folder
        self.name = inner.name

    async def search(self, query: str) -> SearchResults:
        path = self._folder / f"{hashlib.sha256(f'{self.name}:{query}'.encode()).hexdigest()[:24]}.json"
        if path.exists():
            saved = json.loads(path.read_text())
            hits = [redact_document(**hit) for hit in saved["hits"] if not is_ignored(hit["url"])]
            return SearchResults(hits, credits=0)
        results = await self._inner.search(query)
        self._folder.mkdir(parents=True, exist_ok=True)
        found = [{"url": h.url, "title": h.title, "text": h.text} for h in results.hits]
        path.write_text(json.dumps({"query": query, "hits": found}, ensure_ascii=False, indent=1))
        return results


def search_provider(settings: Settings) -> SearchProvider:
    provider = TavilySearch(settings)
    return SavedSearch(provider, settings.search_cache_dir) if settings.search_cache_dir else provider
