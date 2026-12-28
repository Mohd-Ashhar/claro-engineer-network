"""Step 4: run the confirmed queries and keep every result as a possible source."""

from collections.abc import Iterable
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.db import transaction
from app.graph.runtime import RunError, Step, in_parallel
from app.graph.state import AcquisitionState
from app.models import SearchQuery, SourceDocument
from app.services import costs
from app.services.redaction import RedactedDocument
from app.sources.publishers import canonical_url, publisher_of, registers
from app.sources.search import SearchError

_AT_ONCE = 4


async def web_search(state: AcquisitionState, step: Step) -> dict[str, Any]:
    async with transaction() as session:
        # After a restart, queries that already ran are not paid for again.
        waiting = list(
            await session.scalars(
                select(SearchQuery)
                .where(SearchQuery.research_run_id == step.run_id, SearchQuery.execution_status != "succeeded")
                .order_by(SearchQuery.created_at, SearchQuery.id)
            )
        )
    stopped_by: list[SearchError] = []

    async def run(query: SearchQuery) -> None:
        if not stopped_by:
            await step.check_spending()
            if error := await _run_query(step, query):
                stopped_by.append(error)

    await in_parallel(waiting, run, _AT_ONCE)

    async with transaction() as session:
        counts = {
            status: number
            for status, number in await session.execute(
                select(SearchQuery.execution_status, func.count())
                .where(SearchQuery.research_run_id == step.run_id)
                .group_by(SearchQuery.execution_status)
            )
        }
        sources = await session.scalar(
            select(func.count()).select_from(SourceDocument).where(SourceDocument.research_run_id == step.run_id)
        )
    if not counts.get("succeeded"):
        raise RunError(str(stopped_by[0]) if stopped_by else "None of the searches worked. Try again later.")
    step.summary = {"queries_run": counts["succeeded"], "sources_found": sources}
    if missed := sum(counts.values()) - counts["succeeded"]:
        step.summary["queries_not_run"] = missed
    if stopped_by:
        step.summary["note"] = str(stopped_by[0])
    return {}


async def _run_query(step: Step, query: SearchQuery) -> SearchError | None:
    """Returns an error only if there is no point in running the other queries."""
    async with step.tool(step.deps.search.name, {"query": query.query}) as call:
        try:
            found = await step.deps.search.search(query.query)
        except SearchError as exc:
            call.outcome, call.error = "failed", str(exc)
            async with transaction() as session:
                await finish_query(session, query, "failed", error=str(exc))
            return exc if exc.fatal else None
        async with transaction() as session:
            new = await add_sources(session, step, query, found.hits)
            await finish_query(session, query, "succeeded", results=len(found.hits))
            call.search_cost = await costs.search_cost(session, step.deps.search.name, found.credits)
        call.summary = {"results": len(found.hits), "new_sources": new, "credits": found.credits}
    return None


async def add_sources(session: Any, step: Step, query: SearchQuery, hits: Iterable[RedactedDocument]) -> int:
    """Always in the same order: searches that run at once often find the same pages, and would block each other."""
    new = 0
    for hit in sorted(hits, key=lambda h: canonical_url(h.url)):
        new += await _add_source(session, step, query, hit)
    return new


async def _add_source(session: Any, step: Step, query: SearchQuery, hit: RedactedDocument) -> int:
    if canonical_url(hit.url) in {canonical_url(r.url) for r in registers()}:
        return 0  # Every run reads the registers themselves in the next step.
    publisher = publisher_of(hit.url)
    added = await session.execute(
        insert(SourceDocument)
        .values(
            research_run_id=step.run_id,
            search_query_id=query.id,
            source_url=hit.url,
            canonical_url=canonical_url(hit.url),
            source_type=publisher.source_type,
            source_name=publisher.name,
            publisher_family=publisher.family,
            access_mode="search_snippet",
            content_text=f"{hit.title}\n{hit.text}".strip(),
            extracted_content={"title": hit.title},
            redaction_counts=hit.redactions,
        )
        .on_conflict_do_nothing()
        .returning(SourceDocument.id)
    )
    return len(added.all())


async def finish_query(
    session: Any, query: SearchQuery, status: str, *, results: int = 0, error: str | None = None
) -> None:
    await session.execute(
        update(SearchQuery)
        .where(SearchQuery.id == query.id)
        .values(execution_status=status, results_count=results, error_message=error)
    )
