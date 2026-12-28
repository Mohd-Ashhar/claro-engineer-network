"""Structured data passed between the model, the workflow and the API."""

from datetime import datetime
from typing import Literal, get_args
from uuid import UUID

from pydantic import BaseModel, Field

BusinessCategory = Literal[
    "solar_epc",
    "solar_contractor",
    "installation_agency",
    "maintenance_agency",
    "equipment_installer",
    "engineering_firm",
]
QueryCategory = Literal[
    "solar_epc",
    "solar_installer",
    "solar_maintenance",
    "equipment_installer",
    "government_empanelled",
    "business_directory",
]
Language = Literal["en", "te"]
BUSINESS_CATEGORIES: tuple[str, ...] = get_args(BusinessCategory)
QUERY_CATEGORIES: tuple[str, ...] = get_args(QueryCategory)
MIN_QUERIES, MAX_QUERIES = 6, 20


class ParsedGoal(BaseModel):
    """What the model reads in the goal. Checked against the text before use."""

    is_partner_search: bool
    places_named: list[str]
    target_count: int | None
    categories: list[BusinessCategory]
    requirements: list[str]


class PlannedQuery(BaseModel):
    query: str
    category: QueryCategory
    reason: str = ""


class QueryDraft(BaseModel):
    queries: list[PlannedQuery]


class ConfirmedGoal(BaseModel):
    """The goal after the backend has checked it. Shown to the operator."""

    target_count: int
    discovery_target: int
    districts: list[str]
    state: str
    categories: list[BusinessCategory]
    languages: list[Language]
    requirements: list[str]
    notes: list[str] = Field(default_factory=list)


class SearchPlan(BaseModel):
    """Stored in research_runs.search_plan."""

    goal: ConfirmedGoal
    queries: list[PlannedQuery] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    edited: bool = False
    confirmed_at: datetime | None = None
    confirmed_by: UUID | None = None
