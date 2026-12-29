"""Runs the workflow. A separate process from the API: python -m app.worker"""

import asyncio
import contextlib
import logging
import os
import signal
import socket
import tempfile
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool, PoolTimeout
from sqlalchemy.exc import InterfaceError, OperationalError

from app.config import get_settings
from app.db import CHECKPOINT_CONNECTIONS, get_engine, transaction
from app.graph.build import Workflows, build_workflows
from app.graph.runtime import Dependencies, RunError
from app.llm.anthropic_provider import AnthropicProvider
from app.llm.base import LLMError
from app.logging_setup import configure_logging
from app.models import AcquisitionGoal, ResearchRun, WorkflowEvent
from app.services import outbox, retention, runs
from app.sources.fetcher import Fetcher
from app.sources.search import search_provider

logger = logging.getLogger("claro.worker")

# The database is unavailable, which says nothing about the run itself.
_INFRASTRUCTURE = (OperationalError, InterfaceError, psycopg.OperationalError, psycopg.InterfaceError, PoolTimeout)
_BUSY_RETRY_SECONDS = 2.0
_CLEAN_UP_EVERY_SECONDS = 3600.0
# Docker's health check looks at the age of this file.
ALIVE_FILE = Path(tempfile.gettempdir()) / "claro-worker-alive"
_ALIVE_EVERY_SECONDS = 15.0


class Worker:
    def __init__(self, workflows: Workflows, name: str | None = None) -> None:
        self.workflows = workflows
        self.graph = workflows.acquisition
        self.name = name or f"{socket.gethostname()}:{os.getpid()}"

    async def run_forever(self, stop: asyncio.Event) -> None:
        logger.info("worker %s started", self.name)
        clean_up_at = 0.0
        while not stop.is_set():
            try:
                if time.monotonic() >= clean_up_at:
                    await self.clean_up()
                    clean_up_at = time.monotonic() + _CLEAN_UP_EVERY_SECONDS
                worked = await self._until_stopped(stop)
            except _INFRASTRUCTURE as exc:
                logger.error("database unavailable: %s", type(exc).__name__)
                worked = False
            if not worked:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), get_settings().worker_poll_seconds)
        logger.info("worker %s stopped", self.name)

    async def clean_up(self) -> list[UUID]:
        """Delete the data of every run whose 30 days are over. Returns the runs."""
        retention.delete_old_searches(get_settings().search_cache_dir)
        async with transaction() as session:
            waiting = await retention.due(session)
        done = []
        for run_id in waiting:
            try:
                # The saved steps of the workflow first: if this stops halfway, the run is still due next time.
                if isinstance(self.graph.checkpointer, BaseCheckpointSaver):
                    await self.graph.checkpointer.adelete_thread(str(run_id))
                async with transaction() as session:
                    counts = await retention.purge(session, run_id)
            except _INFRASTRUCTURE:
                raise
            except Exception:
                # One run that cannot be deleted must not keep the others.
                logger.exception("the data of run %s could not be deleted", run_id)
                continue
            if counts is not None:
                logger.info("deleted the data of run %s: %s", run_id, counts)
                done.append(run_id)
        return done

    async def _until_stopped(self, stop: asyncio.Event) -> bool:
        """Do one piece of work, giving it up straight away if the process must stop."""
        work, stopping = asyncio.create_task(self.run_once()), asyncio.create_task(stop.wait())
        await asyncio.wait({work, stopping}, return_when=asyncio.FIRST_COMPLETED)
        stopping.cancel()
        if not work.done():
            work.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await work
            return False
        return work.result()

    async def run_once(self) -> bool:
        """Handle one event or one run. Returns False if there was nothing to do."""
        async with transaction() as session:
            event = await outbox.claim(session)
        if event is not None:
            await self._handle_event(event)
            return True
        async with transaction() as session:
            run_id = await runs.claim_next(session, self.name)
        if run_id is None:
            return False
        await self._drive(run_id)
        return True

    async def _handle_event(self, event: WorkflowEvent) -> None:
        try:
            if event.event_type == "learning_requested":
                await self._learn(event)
                return
            async with transaction() as session:
                claimed = await runs.claim_for_event(session, event.research_run_id, self.name)
                if claimed == "busy":
                    await outbox.defer(session, event.id, _BUSY_RETRY_SECONDS)
                    return
            if claimed == "claimed":
                await self._drive(event.research_run_id, event.id)
            elif event.event_type == "campaign_decided":
                await self.workflows.late_decision.ainvoke({"research_run_id": str(event.research_run_id)})
            async with transaction() as session:
                await outbox.mark_done(session, event.id)
        except Exception as exc:
            # A failed step is recorded on the run. Getting here means the event
            # itself was not delivered.
            logger.exception("event %s was not delivered", event.id)
            async with transaction() as session:
                if await outbox.mark_failed(session, event.id, f"{type(exc).__name__}: {exc}"):
                    logger.error("event %s will not be retried", event.id)

    async def _learn(self, event: WorkflowEvent) -> None:
        """Paid for by the person's click, so a failed analysis is not repeated without another one."""
        lock = asyncio.create_task(self._keep_event(event.id))
        about = {"research_run_id": str(event.research_run_id), "campaign_id": event.payload["campaign_id"]}
        try:
            await self.workflows.learning.ainvoke(about)
        except (RunError, LLMError) as exc:
            async with transaction() as session:
                await outbox.give_up(session, event.id, str(exc))
        else:
            async with transaction() as session:
                await outbox.mark_done(session, event.id)
        finally:
            lock.cancel()
            await asyncio.gather(lock, return_exceptions=True)

    async def _keep_event(self, event_id: int) -> None:
        while True:
            await asyncio.sleep(get_settings().run_lease_seconds / 4)
            async with transaction() as session:
                await outbox.extend_lock(session, event_id)

    async def _drive(self, run_id: UUID, event_id: int | None = None) -> None:
        """Advance the run until it pauses, finishes or fails, while holding its lease."""
        advance = asyncio.create_task(self._advance(run_id))
        lease = asyncio.create_task(self._keep_lease(run_id, event_id))
        try:
            await asyncio.wait({advance, lease}, return_when=asyncio.FIRST_COMPLETED)
            if not advance.done():
                lease.result()  # Raises if the lease was lost to a database error.
                logger.info("run %s was cancelled or taken over", run_id)
                return
            async with transaction() as session:
                await runs.settle(session, run_id, self.name, advance.result())
        except (RunError, LLMError) as exc:
            async with transaction() as session:
                await runs.settle(session, run_id, self.name, "failed", str(exc))
        except (*_INFRASTRUCTURE, asyncio.CancelledError):
            # Hand the run back so that any worker can continue it.
            with contextlib.suppress(*_INFRASTRUCTURE):
                async with transaction() as session:
                    await runs.release(session, run_id, self.name)
            raise
        except Exception:
            logger.exception("run %s failed", run_id)
            async with transaction() as session:
                await runs.settle(session, run_id, self.name, "failed", "An unexpected error stopped this run.")
        finally:
            for task in (advance, lease):
                task.cancel()
            await asyncio.gather(advance, lease, return_exceptions=True)

    async def _keep_lease(self, run_id: UUID, event_id: int | None) -> None:
        while True:
            await asyncio.sleep(get_settings().run_lease_seconds / 4)
            async with transaction() as session:
                if not await runs.heartbeat(session, run_id, self.name):
                    return
                if event_id is not None:
                    await outbox.extend_lock(session, event_id)

    async def _advance(self, run_id: UUID) -> str:
        """Start, continue or resume the workflow, whichever its checkpoint calls for."""
        config: Any = {"configurable": {"thread_id": str(run_id)}}
        saved = await self.graph.aget_state(config)
        graph_input: Any = None  # Continue after a crash or a failed step.
        if saved.created_at is None:
            graph_input = await _first_state(run_id)
        elif saved.interrupts:
            graph_input = Command(resume=True)
        elif not saved.next:
            return "completed"
        await self.graph.ainvoke(graph_input, config, durability="sync")
        return "paused" if (await self.graph.aget_state(config)).next else "completed"


async def _first_state(run_id: UUID) -> dict[str, Any]:
    async with transaction() as session:
        run = await session.get_one(ResearchRun, run_id)
        goal = await session.get_one(AcquisitionGoal, run.goal_id)
    return {"research_run_id": str(run_id), "goal_id": str(goal.id), "original_goal": goal.original_goal}


@asynccontextmanager
async def checkpointer() -> AsyncIterator[AsyncPostgresSaver]:
    pool: AsyncConnectionPool[Any] = AsyncConnectionPool(
        get_settings().database_url,
        min_size=1,
        max_size=CHECKPOINT_CONNECTIONS,
        open=False,
        check=AsyncConnectionPool.check_connection,
        kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row},
    )
    async with pool:
        yield AsyncPostgresSaver(pool)


async def show_alive() -> None:
    """Stops when the process hangs, even if the process itself is still there."""
    while True:
        ALIVE_FILE.touch()
        await asyncio.sleep(_ALIVE_EVERY_SECONDS)


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    stop = asyncio.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(name, stop.set)
    fetcher = Fetcher()
    dependencies = Dependencies(llm=AnthropicProvider(settings), search=search_provider(settings), fetcher=fetcher)
    alive = asyncio.create_task(show_alive())
    async with checkpointer() as saver:
        await Worker(build_workflows(dependencies, saver)).run_forever(stop)
    alive.cancel()
    await fetcher.aclose()
    await get_engine().dispose()


if __name__ == "__main__":
    asyncio.run(main())
