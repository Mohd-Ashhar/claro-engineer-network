"""Drives a research run through the API and the worker."""

from typing import Any

import httpx

from app.worker import Worker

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
