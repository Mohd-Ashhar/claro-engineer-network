"""Step 6: turn sources into businesses, each with the words that support it."""

from collections import Counter
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select, update

from app.db import transaction
from app.graph.contracts import PageReading
from app.graph.runtime import RunError, Step, in_parallel
from app.graph.state import AcquisitionState
from app.llm.base import LLMError
from app.models import SourceDocument
from app.services import extraction
from app.services.businesses import save_found
from app.services.redaction import redact_document

_AT_ONCE = 6
# Nothing after these would work either.
_FATAL = {"missing_api_key", "invalid_api_key"}


async def structured_extraction(state: AcquisitionState, step: Step) -> dict[str, Any]:
    async with transaction() as session:
        waiting = list(
            await session.scalars(
                select(SourceDocument)
                .where(SourceDocument.research_run_id == step.run_id, SourceDocument.extraction_status == "pending")
                .order_by(SourceDocument.created_at, SourceDocument.id)
            )
        )
    outcomes: Counter[str] = Counter()
    for source in waiting:
        if source.source_type == "official_register":
            found = extraction.register_findings(source)
            async with transaction() as session:
                for business in found:
                    await save_found(session, step.run_id, business)
                await _mark(session, [source], "extracted" if found else "no_business")
            outcomes["from_registers"] += len(found)

    units = _group([s for s in waiting if s.source_type != "official_register"])
    unread: list[tuple[list[SourceDocument], LLMError]] = []

    async def read(sources: list[SourceDocument]) -> None:
        try:
            await _read_unit(step, sources, outcomes)
        except LLMError as exc:
            if exc.code in _FATAL:
                raise
            unread.append((sources, exc))

    await in_parallel(units, read, _AT_ONCE)
    if unread and not outcomes["read_by_model"]:
        # The sources stay pending, so continuing the run tries them again.
        raise RunError(f"The model could not read any source. {unread[-1][1].message}")
    async with transaction() as session:
        for sources, error in unread:
            outcomes["not_read_by_model"] += 1
            await _mark(session, sources, "failed", error.message)
    step.summary = dict(outcomes)
    return {}


def _group(sources: Sequence[SourceDocument]) -> list[list[SourceDocument]]:
    """Pages of one unknown site are read together, because they usually describe one business."""
    groups: dict[str, list[SourceDocument]] = {}
    for source in sources:
        alone = extraction.publisher_known([source])
        groups.setdefault(str(source.id) if alone else source.publisher_family, []).append(source)
    return list(groups.values())


async def _read_unit(step: Step, sources: list[SourceDocument], outcomes: Counter[str]) -> None:
    if not extraction.worth_reading(sources):
        outcomes["not_about_solar_in_the_area"] += 1
        async with transaction() as session:
            await _mark(session, sources, "no_business")
        return

    fetched = [s for s in sources if s.access_mode == "fetched"]
    # Snippets of a site add nothing once its pages have been read.
    used = fetched if extraction.worth_reading(fetched) else sources[: len(fetched) + 3]
    documents = [
        redact_document(url=s.source_url, title="", text=extraction.relevant_part(s.content_text or "")) for s in used
    ]
    reading = await step.ask_model(
        task="extraction",
        prompt_name="business_reader",
        prompt="Record the solar businesses these pages connect with Warangal or Hanamkonda district.",
        schema=PageReading,
        documents=documents,
        effort="low",
        about={"site": sources[0].source_name, "pages": len(used)},
    )
    checked = extraction.check_reading(reading, used)
    outcomes["read_by_model"] += 1
    outcomes["businesses_found"] += len(checked.businesses)
    for reason, count in checked.dropped.items():
        outcomes[f"dropped_{reason}"] += count

    async with transaction() as session:
        if any(b.owns_source for b in checked.businesses):
            for source in sources:
                source.source_type = "company_website"
            await session.execute(
                update(SourceDocument)
                .where(SourceDocument.id.in_([s.id for s in sources]))
                .values(source_type="company_website")
            )
        for business in checked.businesses:
            await save_found(session, step.run_id, business)
        await _mark(session, sources, "extracted" if checked.businesses else "no_business")


async def _mark(session: Any, sources: Sequence[SourceDocument], status: str, error: str | None = None) -> None:
    for source in sources:
        final, reason = status, source.extracted_content.get("not_read")
        if status == "no_business" and reason in ("refused", "robots"):
            final = "blocked"
        elif status == "no_business" and reason == "failed":
            final = "failed"
        await session.execute(
            update(SourceDocument)
            .where(SourceDocument.id == source.id)
            .values(extraction_status=final, error_message=error or source.error_message)
        )
