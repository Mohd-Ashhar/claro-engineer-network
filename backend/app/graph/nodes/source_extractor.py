"""Step 5: read the official registers and the pages found by search.

A page we may not read keeps its search snippet, which is enough to notice a
business but not to prove anything about it.
"""

import hashlib
from collections import Counter
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import exists, select, update
from sqlalchemy.dialects.postgresql import insert

from app.db import transaction
from app.graph.runtime import Step, ToolCall, in_parallel
from app.graph.state import AcquisitionState
from app.models import BusinessEvidence, SourceDocument
from app.services.geography import geography
from app.services.solar import mentions_solar
from app.sources.fetcher import FetchError
from app.sources.page import Page, read_page
from app.sources.publishers import Register, canonical_url, host_of, publisher_of, registers, registrable_domain
from app.sources.tgredco import OtherSupplier, RegisterRow, UnreadableRegister, parse_register

_SITES_AT_ONCE = 20
MAX_PAGES_PER_SITE = 3
_REGISTER_BYTES = 15_000_000


async def source_extractor(state: AcquisitionState, step: Step) -> dict[str, Any]:
    outcomes: Counter[str] = Counter()
    await in_parallel(registers(), lambda register: _read_register(step, register, outcomes), 1)

    async with transaction() as session:
        # A hash is set once a source has been dealt with, whether or not it could be read.
        waiting = list(
            await session.scalars(
                select(SourceDocument)
                .where(SourceDocument.research_run_id == step.run_id, SourceDocument.content_hash.is_(None))
                .order_by(SourceDocument.created_at, SourceDocument.id)
            )
        )
    sites: dict[str, list[SourceDocument]] = {}
    for source in waiting:
        sites.setdefault(source.publisher_family, []).append(source)
    await in_parallel(sites.values(), lambda sources: _read_site(step, sources, outcomes), _SITES_AT_ONCE)

    step.summary = {"sites": len(sites), **outcomes}
    return {}


async def _read_register(step: Step, register: Register, outcomes: Counter[str]) -> None:
    async with transaction() as session:
        if await session.scalar(
            select(SourceDocument.id).where(
                SourceDocument.research_run_id == step.run_id,
                SourceDocument.canonical_url == canonical_url(register.url),
            )
        ):
            return
    async with step.tool("read_register", {"register": register.name}) as call:
        try:
            pdf = await step.deps.fetcher.fetch(register.url, accept="application/pdf", max_bytes=_REGISTER_BYTES)
            found = parse_register(pdf.body)
        except (FetchError, UnreadableRegister) as exc:
            call.outcome, call.error = "failed", str(exc)
            outcomes["registers_failed"] += 1
            return
        # Without street addresses or contact columns.
        suppliers: list[RegisterRow | OtherSupplier] = [*found.rows, *found.others]
        lines = [register.name, *([found.category] if found.category else []), *(s.line for s in suppliers)]
        text = "\n".join(lines)
        async with transaction() as session:
            await session.execute(
                insert(SourceDocument).values(
                    research_run_id=step.run_id,
                    source_url=register.url,
                    canonical_url=canonical_url(register.url),
                    source_type="official_register",
                    source_name=register.name,
                    publisher_family=registrable_domain(host_of(register.url)),
                    access_mode="fetched",
                    content_hash=_hash(text),
                    content_text=text,
                    extracted_content={
                        "title": register.name,
                        "category": found.category,
                        "suppliers_listed": found.total,
                        "rows": [asdict(row) for row in found.rows],
                        "others": [asdict(supplier) for supplier in found.others],
                    },
                    published_at=_start_of(found.published),
                    date_basis=found.date_basis,
                )
            )
        call.summary = {"suppliers_listed": found.total, "in_area": len(found.rows)}
        outcomes["registers_read"] += 1


async def _read_site(step: Step, sources: list[SourceDocument], outcomes: Counter[str]) -> None:
    """Read the pages search found on one site. For a company's own site, also its main pages.

    A site that has not mentioned the area gets one page to do so. In real runs, reading
    further on such sites found almost nothing.
    """
    seen = {s.canonical_url for s in sources}
    read = 0
    more: list[str] = []
    about_solar = False
    in_area = any(geography().mentions_area(s.content_text or "") for s in sources)
    for source in sources:
        if not publisher_of(source.source_url).may_fetch:
            await _keep_snippet(source, "refused", "This site does not allow automated reading.")
            outcomes["snippet_only"] += 1
        elif read >= (MAX_PAGES_PER_SITE if in_area else 1):
            await _keep_snippet(source, "enough", "Enough other pages of this site were read.")
            outcomes["snippet_only"] += 1
        else:
            page = await _read(step, source.source_url, outcomes, source)
            if page:
                read += 1
                about_solar = about_solar or mentions_solar(page.document.text)
                in_area = in_area or geography().mentions_area(page.document.text)
                more += page.links

    first = sources[0]
    if publisher_of(first.source_url).known or not (about_solar and in_area):
        return
    home = f"https://{host_of(first.source_url)}/"
    for url in dict.fromkeys([home, *more]):
        if read >= MAX_PAGES_PER_SITE:
            return
        if canonical_url(url) not in seen:
            seen.add(canonical_url(url))
            read += await _read(step, url, outcomes, None, like=first) is not None


async def read_into(step: Step, source: SourceDocument, outcomes: Counter[str]) -> None:
    """Replace a search summary with the page itself, if it can be read."""
    await _read(step, source.source_url, outcomes, source)


async def _read(
    step: Step, url: str, outcomes: Counter[str], source: SourceDocument | None, like: SourceDocument | None = None
) -> Page | None:
    """Fetch and store one page. Without a source, a new one is added only if the page can be read."""
    async with step.tool("fetch", {"url": url}) as call:
        try:
            page = read_page(await step.deps.fetcher.fetch(url))
            if page.is_empty:
                raise FetchError("unsupported", "The page shows its content only with JavaScript.")
        except (FetchError, ValueError) as exc:
            reason = exc.reason if isinstance(exc, FetchError) else "unsupported"
            await _not_read(call, source, reason, str(exc), outcomes)
            return None
        added = await _store(step, page, source, like)
        call.summary = {"characters": len(page.document.text), "removed": page.document.redactions}
        outcomes["pages_read"] += added
    return page


async def _not_read(
    call: ToolCall, source: SourceDocument | None, reason: str, message: str, outcomes: Counter[str]
) -> None:
    # A refusal is an answer, not an error.
    call.outcome, call.error = ("failed" if reason == "failed" else "skipped"), message
    if source is not None:
        await _keep_snippet(source, reason, message)
        outcomes["snippet_only"] += 1


async def _store(step: Step, page: Page, source: SourceDocument | None, like: SourceDocument | None) -> int:
    document = page.document
    publisher = publisher_of(document.url)  # A redirect may have led to another site.
    text = f"{document.title}\n{document.text}".strip()
    values = {
        "source_url": document.url,
        "source_type": publisher.source_type,
        "source_name": publisher.name,
        "publisher_family": publisher.family,
        "access_mode": "fetched",
        "content_hash": _hash(text),
        "content_text": text,
        "extracted_content": {"title": document.title},
        "redaction_counts": document.redactions,
        "retrieved_at": datetime.now(UTC),
        "published_at": page.published,
        "date_basis": "page_metadata" if page.published else "none",
        "error_message": None,
    }
    async with transaction() as session:
        if source is not None:
            await session.get_one(SourceDocument, source.id, with_for_update=True)
            if await session.scalar(select(exists().where(BusinessEvidence.source_document_id == source.id))):
                return 0  # Quotes from the summary have to stay in the stored text.
            await session.execute(update(SourceDocument).where(SourceDocument.id == source.id).values(**values))
            return 1
        assert like is not None  # noqa: S101
        added = await session.execute(
            insert(SourceDocument)
            .values(
                research_run_id=step.run_id,
                search_query_id=like.search_query_id,
                canonical_url=canonical_url(document.url),
                **values,
            )
            .on_conflict_do_nothing()
            .returning(SourceDocument.id)
        )
        return len(added.all())


async def _keep_snippet(source: SourceDocument, reason: str, message: str) -> None:
    async with transaction() as session:
        await session.execute(
            update(SourceDocument)
            .where(SourceDocument.id == source.id)
            .values(
                content_hash=_hash(source.content_text or ""),
                extracted_content={**source.extracted_content, "not_read": reason},
                error_message=message,
            )
        )


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _start_of(day: Any) -> datetime | None:
    return datetime(day.year, day.month, day.day, tzinfo=UTC) if day else None
