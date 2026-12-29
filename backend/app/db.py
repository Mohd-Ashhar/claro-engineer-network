"""Database engine and session handling."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings

ENGINE_CONNECTIONS = 6
CHECKPOINT_CONNECTIONS = 2


@lru_cache
def get_engine() -> AsyncEngine:
    url = get_settings().database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    # Prepared statements are off because hosted Supabase is reached through a pooler.
    # That pooler allows 15 connections for each database user. The API and the worker have one engine each, and
    # the worker keeps its checkpoints through CHECKPOINT_CONNECTIONS more. Callers wait for a free connection.
    return create_async_engine(
        url,
        pool_size=3,
        max_overflow=ENGINE_CONNECTIONS - 3,
        pool_timeout=60,
        pool_pre_ping=True,
        connect_args={"prepare_threshold": None},
    )


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


@asynccontextmanager
async def transaction() -> AsyncIterator[AsyncSession]:
    """One unit of work: commits on success, rolls back on any error."""
    async with get_sessionmaker()() as session, session.begin():
        yield session


async def _request_session() -> AsyncIterator[AsyncSession]:
    async with transaction() as session:
        yield session


# scope="function" commits before the response is sent, so a client never sees a
# success message for work that then failed to commit.
Session = Annotated[AsyncSession, Depends(_request_session, scope="function")]
