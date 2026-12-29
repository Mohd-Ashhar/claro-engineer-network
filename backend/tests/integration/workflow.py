"""Drives a research run through the API and the worker."""

from typing import Any

import httpx

from app.services.redaction import redact_document
from app.sources.search import SearchError, SearchResults
from app.worker import Worker
from tests.fakes import FakeSearch

GOAL = {
    "goal": "Find 20 reliable solar installers near Warangal",
    "target_count": 20,
    "district": "Warangal",
    "state": "Telangana",
}


async def read(client: httpx.AsyncClient, headers: Any, run_id: str) -> dict[str, Any]:
    return (await client.get(f"/api/v1/runs/{run_id}", headers=headers)).json()["data"]  # type: ignore[no-any-return]


async def drain(worker: Worker) -> int:
    count = 0
    while await worker.run_once():
        count += 1
    return count


async def confirm_plan(client: httpx.AsyncClient, headers: Any, worker: Worker, run_id: str, queries: int = 7) -> None:
    """Plan the run and confirm a shorter plan. The caller lets the worker continue."""
    await drain(worker)
    plan = (await read(client, headers, run_id))["plan"]["queries"][:queries]
    kept = [{k: q[k] for k in ("query", "category")} for q in plan]
    done = await client.post(f"/api/v1/runs/{run_id}/confirm-plan", json={"queries": kept}, headers=headers)
    assert done.status_code == 200, done.text


NEWS = "https://telanganatoday.com/zenith"
SITE = "https://zenithpumps.example/"
# Found only by the search for one business. The check reads three sites before it asks the model.
MORE = {
    # The NUL character is one that PostgreSQL cannot store.
    NEWS: "Solar plant\x00 for a school\nZenith Pumps (TSRE990002) completed a solar plant in Warangal in March 2026",
    SITE: "Zenith Pumps\nZenith Pumps, Regn TSRE990002. We install solar pumps and offer maintenance",
}


class Search(FakeSearch):
    """Searches for one business also find the extra pages."""

    def __init__(self, extra: dict[str, str], broken_for: str = "nothing") -> None:
        super().__init__()
        self.extra, self.broken_for = extra, broken_for

    async def search(self, query: str) -> SearchResults:
        if self.broken_for in query:
            raise SearchError("The search service did not answer.")
        found = await super().search(query)
        if "Zenith" not in query:
            return found
        summary = "Zenith Pumps. Solar work in Warangal"
        extra = [redact_document(url=u, title=t.split("\n")[0], text=summary) for u, t in self.extra.items()]
        return SearchResults([*found.hits, *extra], credits=1)


async def decide(
    client: httpx.AsyncClient, headers: Any, campaign: str, action: str = "approve", version: int = 1, **body: Any
) -> httpx.Response:
    if action != "approve":
        body = {"comments": "Too expensive", **body}
    return await client.post(
        f"/api/v1/campaigns/{campaign}/{action}", json={"version": version, **body}, headers=headers
    )
