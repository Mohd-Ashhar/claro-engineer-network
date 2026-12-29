"""Assembles the acquisition workflow."""

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.graph.nodes.business_segmentation import business_segmentation
from app.graph.nodes.campaign_generation import campaign_generation
from app.graph.nodes.entity_resolution import entity_resolution
from app.graph.nodes.evidence_verification import evidence_verification
from app.graph.nodes.goal_parser import goal_parser
from app.graph.nodes.offer_validator import offer_validator
from app.graph.nodes.plan_confirmation import plan_confirmation
from app.graph.nodes.research_planner import research_planner
from app.graph.nodes.source_extractor import source_extractor
from app.graph.nodes.structured_extraction import structured_extraction
from app.graph.nodes.trust_scoring import trust_scoring
from app.graph.nodes.verification_planner import verification_planner
from app.graph.nodes.web_search import web_search
from app.graph.runtime import Agent, Dependencies, NodeFunction, as_node
from app.graph.state import STAGES, AcquisitionState

_STEPS: dict[str, tuple[Agent, NodeFunction]] = {
    "goal_parser": ("scout", goal_parser),
    "research_planner": ("scout", research_planner),
    "plan_confirmation": ("system", plan_confirmation),
    "web_search": ("scout", web_search),
    "source_extractor": ("scout", source_extractor),
    "structured_extraction": ("scout", structured_extraction),
    "entity_resolution": ("scout", entity_resolution),
    "verification_planner": ("analyst", verification_planner),
    "evidence_verification": ("analyst", evidence_verification),
    "trust_scoring": ("analyst", trust_scoring),
    "business_segmentation": ("analyst", business_segmentation),
    "campaign_generation": ("campaign", campaign_generation),
    "offer_validator": ("campaign", offer_validator),
}


def build_graph(deps: Dependencies, checkpointer: BaseCheckpointSaver[Any]) -> CompiledStateGraph[Any, Any, Any, Any]:
    graph = StateGraph(AcquisitionState)
    previous = START
    for name in STAGES:
        agent, function = _STEPS[name]
        graph.add_node(name, as_node(deps, agent, name, function))  # type: ignore[call-overload]
        graph.add_edge(previous, name)
        previous = name
    graph.add_edge(previous, END)
    return graph.compile(checkpointer=checkpointer)
