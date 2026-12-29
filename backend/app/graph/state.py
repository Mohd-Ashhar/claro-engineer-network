"""Workflow state. Holds identifiers, counts and short structured values, never page text:
everything here is written to the checkpoint tables."""

import operator
from typing import Annotated, Any, TypedDict

# In order. The execution monitor shows these stages.
STAGES: dict[str, str] = {
    "goal_parser": "Read the goal",
    "research_planner": "Plan the research",
    "plan_confirmation": "Confirm the plan",
    "web_search": "Search the web",
    "source_extractor": "Read the sources",
    "structured_extraction": "Pick out businesses",
    "entity_resolution": "Remove duplicates",
    "verification_planner": "Choose whom to check",
    "evidence_verification": "Look for proof",
    "trust_scoring": "Score the evidence",
    "business_segmentation": "Group the businesses",
    "campaign_generation": "Write the campaigns",
    "offer_validator": "Check offers and wording",
}


class AcquisitionState(TypedDict, total=False):
    goal_id: str
    research_run_id: str
    original_goal: str
    parsed_goal: dict[str, Any]
    search_queries: list[str]
    execution_errors: Annotated[list[dict[str, str]], operator.add]
