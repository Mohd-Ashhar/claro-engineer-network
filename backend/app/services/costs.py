"""Turns usage into money with the prices in provider_pricing."""

import logging
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.base import Usage
from app.models import ProviderPrice

logger = logging.getLogger(__name__)
_MILLION = Decimal(1_000_000)


async def _price(session: AsyncSession, provider: str, sku: str, prompt_tokens: int = 0) -> ProviderPrice | None:
    price = await session.scalar(
        select(ProviderPrice)
        .where(
            ProviderPrice.provider == provider,
            ProviderPrice.sku == sku,
            ProviderPrice.min_prompt_tokens <= prompt_tokens,
            ProviderPrice.effective_from <= func.current_date(),
        )
        .order_by(ProviderPrice.effective_from.desc(), ProviderPrice.min_prompt_tokens.desc())
        .limit(1)
    )
    if price is None:
        logger.error("no price for %s %s; add it to provider_pricing", provider, sku)
    return price


async def llm_cost(session: AsyncSession, model: str, usage: Usage) -> Decimal | None:
    """None means the price is unknown, which is not the same as free."""
    # The size of the prompt decides the price tier for the whole call.
    price = await _price(session, "anthropic", model, usage.prompt_tokens)
    if price is None:
        return None
    total = (
        usage.input_tokens * price.input_per_mtok
        + usage.output_tokens * price.output_per_mtok
        + usage.cache_read_tokens * price.cache_read_per_mtok
        + usage.cache_write_tokens * price.cache_write_per_mtok
    )
    return total / _MILLION


async def search_cost(session: AsyncSession, provider: str, units: int) -> Decimal | None:
    price = await _price(session, provider, "search_credit")
    return None if price is None else price.per_unit * units
