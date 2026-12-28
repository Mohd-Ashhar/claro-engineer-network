"""Step 9: look for more evidence about each chosen business.

For every business the first search always runs, and the best results are read. The model
then sees what names the business and may open more pages or search once more, within fixed
limits. It only points at passages: services/evidence_check.py decides what they prove.
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from app.db import transaction
from app.graph.contracts import EvidenceReading, OpenPage, SearchWeb
from app.graph.nodes.source_extractor import read_into
from app.graph.nodes.web_search import add_source, finish_query
from app.graph.runtime import RunError, Step, in_parallel
from app.graph.state import AcquisitionState
from app.llm.base import FATAL_CODES, LLMError, Tool, ToolAnswer
from app.models import Business, BusinessEvidence, BusinessIdentifier, RunBusiness, SearchQuery, SourceDocument
from app.services import costs, evidence_check
from app.services.businesses import save_claim
from app.services.entity_resolution import address_carries_name, address_keys_in, core_name, normalise_name
from app.services.evidence import Claim, find_excerpt
from app.services.extraction import relevant_part
from app.services.redaction import RedactedDocument, clean, redact_document
from app.services.scoring import assess, rules
from app.services.verification import load_firm, load_subjects
from app.sources.publishers import canonical_url, host_of, is_shared_host, publisher_of
from app.sources.search import SearchError

_AT_ONCE = 5
_KNOWN_SOURCES, _RESULTS, _OWN_PAGES = 3, 8, 2

_OPEN = Tool("open_page", "Read the whole page of a numbered source. Works only where the list says so.", OpenPage)
_SEARCH = Tool(
    "search_web",
    "Search the web once more. The query has to contain the business's name. Results get the next free numbers.",
    SearchWeb,
)


async def evidence_verification(state: AcquisitionState, step: Step) -> dict[str, Any]:
    async with transaction() as session:
        # After a restart, businesses that were already looked up are not paid for again.
        waiting = list(
            await session.scalars(
                select(RunBusiness.business_id)
                .where(
                    RunBusiness.research_run_id == step.run_id,
                    RunBusiness.selected_for_verification,
                    RunBusiness.evidence_checked_at.is_(None),
                )
                .order_by(RunBusiness.business_id)
            )
        )
        registers = list(
            await session.scalars(
                select(SourceDocument).where(
                    SourceDocument.research_run_id == step.run_id, SourceDocument.source_type == "official_register"
                )
            )
        )
    outcomes: Counter[str] = Counter()
    errors: list[LLMError] = []

    async def check(business_id: UUID) -> None:
        try:
            await _Check(step, business_id, registers, outcomes).run()
        except LLMError as exc:
            if exc.code in FATAL_CODES:
                raise
            errors.append(exc)

    await in_parallel(waiting, check, _AT_ONCE)
    if errors and len(errors) == len(waiting):
        # Nothing was marked as checked, so continuing the run tries again.
        raise RunError(f"The model could not check any business. {errors[-1].message}")
    if errors:
        outcomes["not_checked_by_model"] = len(errors)
    step.summary = dict(outcomes)
    return {}


class _Check:
    """The check of one business."""

    def __init__(
        self, step: Step, business_id: UUID, registers: Sequence[SourceDocument], outcomes: Counter[str]
    ) -> None:
        self._step, self._id, self._registers, self._outcomes = step, business_id, registers, outcomes
        self._sources: dict[int, SourceDocument] = {}
        self._searches_left = rules().agent["extra_searches"]

    async def run(self) -> None:
        async with transaction() as session:
            self._firm = await load_firm(session, self._step.run_id, self._id)
            subjects = await load_subjects(session, self._step.run_id, [self._id])
            self._missing = assess(subjects[self._id]).missing
            known = list(
                await session.scalars(
                    select(SourceDocument).where(
                        SourceDocument.id.in_(self._firm.found_on), SourceDocument.source_type != "official_register"
                    )
                )
            )
        firm = self._firm
        # Pages that were read come before search summaries.
        self._add(sorted(known, key=lambda s: (s.access_mode != "fetched", s.canonical_url))[:_KNOWN_SOURCES])
        words = "" if "solar" in firm.name.lower() else " solar"
        try:
            self._add(await self._search(f"{firm.name}{words} {firm.places[0][0]}"))
        except SearchError:
            self._outcomes["searches_failed"] += 1
        await in_parallel(self._worth_reading(), self._read, rules().agent["first_pages"])

        reading = await self._step.ask_model_with_tools(
            task="verification",
            prompt_name="evidence_checker",
            prompt=self._prompt(),
            schema=EvidenceReading,
            tools=[(_OPEN, self._open_page), (_SEARCH, self._search_again)],
            most_calls=rules().agent["tool_calls"],
            documents=[self._document(s) for s in self._sources.values()],
            effort="medium",
            about={"business": firm.name, "sources": len(self._sources)},
        )
        checked = evidence_check.check_findings(reading, firm, self._sources)
        await self._save(checked, self._register_claims())
        self._outcomes["businesses_checked"] += 1
        for reason, count in checked.dropped.items():
            self._outcomes[f"dropped_{reason}"] += count

    def _add(self, sources: Iterable[SourceDocument]) -> list[int]:
        """Give sources that are new to this check the next numbers."""
        have, added = {s.id for s in self._sources.values()}, []
        for source in sources:
            if source.id not in have:
                number = len(self._sources) + 1
                self._sources[number] = source
                added.append(number)
        return added

    def _looks_own(self, source: SourceDocument) -> bool:
        host = host_of(source.source_url)
        return source.publisher_family in self._firm.domains or address_carries_name(self._firm.name, host)

    def _worth_reading(self) -> list[int]:
        """One page of each of the best sites: its own website, then news, then the order of the search."""
        closed = [(n, s) for n, s in self._sources.items() if s.access_mode != "fetched" and self._can_open(s)]
        closed.sort(key=lambda x: (not self._looks_own(x[1]), x[1].source_type != "news", x[0]))
        sites: dict[str, int] = {}
        for number, source in closed:
            sites.setdefault(source.publisher_family, number)
        return list(sites.values())[: rules().agent["first_pages"]]

    async def _read(self, number: int) -> bool:
        """Replace a search summary with the page, if the site allows it."""
        source = self._sources[number]
        await read_into(self._step, source, self._outcomes)
        async with transaction() as session:
            self._sources[number] = await session.get_one(SourceDocument, source.id)
        return self._sources[number].access_mode == "fetched"

    def _document(self, source: SourceDocument) -> RedactedDocument:
        text = relevant_part(source.content_text or "", self._firm.names)
        return redact_document(url=source.source_url, title="", text=text)

    def _prompt(self) -> str:
        firm = self._firm
        lines = [f"The business to check: {firm.name}"]
        if len(firm.names) > 1:
            lines.append(f"Also written: {'; '.join(firm.names[1:])}")
        places = dict.fromkeys(
            f"{'serves' if kind == 'service_area' else 'has an address in'} {town}" for town, _, kind in firm.places
        )
        lines.append(f"Known so far: {', '.join(places)}")
        if firm.registrations:
            lines.append(f"Registration numbers: {', '.join(sorted(firm.registrations))}")
        if firm.domains:
            lines.append(f"Website: {', '.join(sorted(firm.domains))}")
        recorded = [(n, firm.recorded[s.id]) for n, s in self._sources.items() if s.id in firm.recorded]
        if recorded:
            lines += ["", "Already recorded, do not repeat:"]
            lines += [f"- from source {n}: {', '.join(what)}" for n, what in recorded]
        if self._missing:
            lines += ["", "Not shown yet, so look for these first:", *(f"- {what}" for what in self._missing)]
        lines += ["", "Sources:"] if self._sources else ["", "The first search found nothing that names this business."]
        lines += [self._describe(n) for n in self._sources]
        lines += ["", f"You can make at most {rules().agent['tool_calls']} calls, of which 1 can be a search."]
        return "\n".join(lines)

    def _describe(self, number: int) -> str:
        source = self._sources[number]
        if source.access_mode == "fetched":
            state = "page, shown above"
        elif self._can_open(source):
            state = "search summary, can be opened"
        else:
            state = "search summary, cannot be opened"
        return f"{number}. {source.source_name}: {state}"

    def _can_open(self, source: SourceDocument) -> bool:
        # Quotes from the summary may already be stored, and they have to stay in the stored text.
        tried = source.extracted_content.get("not_read") not in (None, "enough")
        return publisher_of(source.source_url).may_fetch and not tried and source.id not in self._firm.found_on

    async def _search(self, query: str) -> list[SourceDocument]:
        """Run a query and keep only results that name the business."""
        step, firm, provider = self._step, self._firm, self._step.deps.search.name
        await step.check_spending()
        async with step.tool(provider, {"query": query, "business": firm.name}) as call:
            async with transaction() as session:
                row = insert(SearchQuery).values(
                    research_run_id=step.run_id,
                    query=query,
                    category="verification",
                    source_provider=provider,
                )
                query_id = await session.scalar(
                    row.on_conflict_do_update(
                        index_elements=["research_run_id", "source_provider", "query"], set_={"query": query}
                    ).returning(SearchQuery.id)
                )
                searched = await session.get_one(SearchQuery, query_id)
            try:
                found = await step.deps.search.search(query)
            except SearchError as exc:
                call.outcome, call.error = "failed", str(exc)
                async with transaction() as session:
                    await finish_query(session, searched, "failed", error=str(exc))
                raise
            hits = [h for h in found.hits if evidence_check.mentions_firm(firm, f"{h.title}\n{h.text}")]
            async with transaction() as session:
                new = 0
                for hit in hits:
                    new += await add_source(session, step, searched, hit)
                await finish_query(session, searched, "succeeded", results=len(found.hits))
                call.search_cost = await costs.search_cost(session, provider, found.credits)
                rows = {
                    s.canonical_url: s
                    for s in await session.scalars(
                        select(SourceDocument).where(
                            SourceDocument.research_run_id == step.run_id,
                            SourceDocument.source_type != "official_register",
                            SourceDocument.canonical_url.in_([canonical_url(h.url) for h in hits]),
                        )
                    )
                }
            call.summary = {
                "results": len(found.hits),
                "name_the_business": len(hits),
                "new_sources": new,
                "credits": found.credits,
            }
        self._outcomes["searches"] += 1
        ordered = [rows[url] for url in dict.fromkeys(canonical_url(h.url) for h in hits) if url in rows]
        # What others say about the business is worth more than further pages of its own site.
        own = [s for s in ordered if self._looks_own(s)]
        return [*(s for s in ordered if s not in own), *own[:_OWN_PAGES]][:_RESULTS]

    # --- What the model may ask for ---------------------------------------------

    async def _open_page(self, wanted: OpenPage) -> ToolAnswer:
        source = self._sources.get(wanted.source)
        if source is None:
            return ToolAnswer("There is no source with this number.", failed=True)
        if source.access_mode == "fetched":
            return ToolAnswer("You already have this page.")
        if not self._can_open(source):
            return ToolAnswer("This page cannot be opened. Use its summary.", failed=True)
        if not await self._read(wanted.source):
            return ToolAnswer("The page could not be read. Use its summary.", failed=True)
        return ToolAnswer("The page is above.", [self._document(self._sources[wanted.source])], [wanted.source])

    async def _search_again(self, wanted: SearchWeb) -> ToolAnswer:
        query = " ".join(wanted.query.split())
        name = core_name(self._firm.name) or normalise_name(self._firm.name)
        if self._searches_left < 1:
            return ToolAnswer("No searches are left.", failed=True)
        if not set(name.split()) & set(normalise_name(query).split()) or len(query) > 150 or clean(query) != query:
            return ToolAnswer("The query has to be short and contain the business's name.", failed=True)
        self._searches_left -= 1
        try:
            added = self._add(await self._search(query))
        except SearchError as exc:
            return ToolAnswer(str(exc), failed=True)
        if not added:
            return ToolAnswer("No further result names this business.")
        described = "\n".join(self._describe(n) for n in added)
        return ToolAnswer(f"New sources:\n{described}", [self._document(self._sources[n]) for n in added], added)

    # --- Storing ------------------------------------------------------------------

    def _register_claims(self) -> list[tuple[Claim, SourceDocument]]:
        if self._firm.officially_listed:
            return []
        own = [s for s in self._sources.values() if s.publisher_family in self._firm.domains]
        addresses = frozenset(k for s in own for k in address_keys_in(s.content_text or ""))
        return [
            (claim, register)
            for register in self._registers
            for claim in evidence_check.check_register(self._firm, register, addresses)
        ]

    async def _save(
        self, checked: evidence_check.Checked, from_registers: Sequence[tuple[Claim, SourceDocument]]
    ) -> None:
        firm, run_id = self._firm, self._step.run_id
        own_families = set(firm.domains)
        async with transaction() as session:
            await session.get(Business, firm.id, with_for_update=True)
            if checked.website and not is_shared_host(host_of(checked.website.source_url)):
                own_families.add(checked.website.publisher_family)
                await self._keep_website(session, checked.website)
            claims = [*checked.claims, *from_registers]
            used = {s.id for s in self._sources.values()} | {s.id for _, s in claims}
            # Locked in one fixed order, because two checks can use the same source.
            rows = await session.scalars(
                select(SourceDocument).where(SourceDocument.id.in_(used)).order_by(SourceDocument.id).with_for_update()
            )
            sources = {s.id: s for s in rows}
            for claim, source in claims:
                stored = sources[source.id]
                if find_excerpt(claim.excerpt, stored.content_text or "") is None:
                    self._outcomes["dropped_source_changed"] += 1
                    continue
                is_own = stored.publisher_family in own_families and stored.source_type in ("other", "company_website")
                if is_own:
                    stored.source_type = "company_website"
                owner = firm.name if is_own else None
                if await save_claim(session, run_id, firm.id, firm.id, claim, stored, owner):
                    self._outcomes["evidence_added" if claim.grounding == "grounded" else "possible_matches"] += 1
            quoted = set(
                await session.scalars(
                    select(BusinessEvidence.source_document_id).where(BusinessEvidence.source_document_id.in_(used))
                )
            )
            for stored in sources.values():
                if stored.extraction_status == "pending" or stored.id in quoted:
                    stored.extraction_status = "extracted" if stored.id in quoted else "no_business"
            await session.execute(
                update(RunBusiness)
                .where(RunBusiness.research_run_id == run_id, RunBusiness.business_id == firm.id)
                .values(evidence_checked_at=datetime.now(UTC))
            )

    async def _keep_website(self, session: Any, source: SourceDocument) -> None:
        business = await session.get_one(Business, self._firm.id)
        business.website_url = business.website_url or f"https://{host_of(source.source_url)}/"
        await session.execute(
            insert(BusinessIdentifier)
            .values(
                business_id=business.id,
                issuer="web",
                identifier_type="web_domain",
                value=source.publisher_family,
                source_document_id=source.id,
            )
            .on_conflict_do_nothing()
        )
