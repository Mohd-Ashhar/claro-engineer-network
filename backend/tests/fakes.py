"""A stand-in for the model. Business names and places in tests are fictional or generic."""

import asyncio
from collections.abc import Callable
from typing import Any

from app.graph.contracts import QUERY_CATEGORIES, ParsedGoal, PlannedQuery, QueryDraft
from app.llm.base import LLMResult, Usage

USAGE = Usage(input_tokens=1000, output_tokens=200)


def parsed_goal(**changes: Any) -> ParsedGoal:
    values: dict[str, Any] = {
        "is_partner_search": True,
        "places_named": ["Warangal"],
        "target_count": 20,
        "categories": ["solar_contractor"],
        "requirements": ["reliable"],
    }
    return ParsedGoal(**{**values, **changes})


def query_draft() -> QueryDraft:
    topics = {
        "solar_epc": ["solar EPC company Warangal", "ground mounted power plant builder Hanamkonda"],
        "solar_installer": ["rooftop solar installer Hanamkonda", "home solar panel fitting Kazipet"],
        "solar_maintenance": ["solar panel cleaning service Warangal", "inverter repair Hanamkonda"],
        "equipment_installer": ["solar water pump dealer Narsampet", "solar water heater fitting Warangal"],
        "government_empanelled": ["TGREDCO empanelled vendors Telangana", "PM Surya Ghar vendor Warangal"],
        "business_directory": ["renewable energy businesses directory Warangal", "solar shops listing Hanamkonda"],
    }
    assert set(topics) == set(QUERY_CATEGORIES)
    return QueryDraft(
        queries=[PlannedQuery(query=q, category=c, reason="test") for c, qs in topics.items() for q in qs]  # type: ignore[arg-type]
    )


class FakeLLM:
    """Replies by schema. A reply may be a value, an exception, or a function returning either."""

    def __init__(self, **replies: Any) -> None:
        self.replies: dict[str, Any] = {"ParsedGoal": parsed_goal(), "QueryDraft": query_draft(), **replies}
        self.calls: list[str] = []
        self.prompts: list[str] = []
        self.hold: dict[str, asyncio.Event] = {}
        self.reached: dict[str, asyncio.Event] = {}

    async def structured(self, *, prompt: str, schema: type[Any], **_: Any) -> LLMResult[Any]:
        name = schema.__name__
        self.calls.append(name)
        self.prompts.append(prompt)
        if name in self.reached:
            self.reached[name].set()
        if name in self.hold:
            await self.hold[name].wait()
        reply = self.replies[name]
        if isinstance(reply, Callable):  # type: ignore[arg-type]
            reply = reply()
        if isinstance(reply, Exception):
            raise reply
        return LLMResult(data=reply, model="claude-haiku-5-5", usage=USAGE)
