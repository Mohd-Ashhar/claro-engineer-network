"""Assembles the workflows."""

from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.graph.nodes.business_segmentation import business_segmentation
from app.graph.nodes.campaign_generation import campaign_generation
from app.graph.nodes.entity_resolution import entity_resolution
from app.graph.nodes.evidence_verification import evidence_verification
from app.graph.nodes.final_summary import final_summary
from app.graph.nodes.goal_parser import goal_parser
from app.graph.nodes.human_approval import human_approval
from app.graph.nodes.learning_analysis import learning_analysis
from app.graph.nodes.offer_planning import offer_planning
from app.graph.nodes.offer_validator import offer_validator
from app.graph.nodes.plan_confirmation import plan_confirmation
from app.graph.nodes.registration_activation import registration_activation
from app.graph.nodes.research_planner import research_planner
from app.graph.nodes.source_extractor import source_extractor
from app.graph.nodes.structured_extraction import structured_extraction
from app.graph.nodes.trust_scoring import trust_scoring
from app.graph.nodes.verification_planner import verification_planner
from app.graph.nodes.web_search import web_search
from app.graph.runtime import Agent, Dependencies, NodeFunction, as_node
from app.graph.state import STAGES, AcquisitionState, LearningState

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
    "offer_planning": ("campaign", offer_planning),
    "campaign_generation": ("campaign", campaign_generation),
    "offer_validator": ("campaign", offer_validator),
    "human_approval": ("system", human_approval),
    "registration_activation": ("system", registration_activation),
    "final_summary": ("system", final_summary),
}


Graph = CompiledStateGraph[Any, Any, Any, Any]


@dataclass(frozen=True)
class Workflows:
    # The whole path of a run, with its pauses for people.
    acquisition: Graph
    # The last steps on their own, for a campaign that is decided after its run has ended.
    late_decision: Graph
    # Looks at the outcomes of one campaign when a person asks for it.
    learning: Graph


def build_workflows(deps: Dependencies, checkpointer: BaseCheckpointSaver[Any]) -> Workflows:
    return Workflows(_acquisition(deps, checkpointer), _late_decision(deps), _learning(deps))


def _acquisition(deps: Dependencies, checkpointer: BaseCheckpointSaver[Any]) -> Graph:
    graph = StateGraph(AcquisitionState)
    for name in STAGES:
        agent, function = _STEPS[name]
        graph.add_node(name, as_node(deps, agent, name, function))
    in_order = [START, *STAGES][: list(STAGES).index("human_approval") + 2]
    for before, after in pairwise(in_order):
        graph.add_edge(before, after)
    graph.add_conditional_edges("human_approval", _after_approval, ["registration_activation", "final_summary"])
    graph.add_edge("registration_activation", "human_approval")
    graph.add_edge("final_summary", END)
    return graph.compile(checkpointer=checkpointer)


def _after_approval(state: AcquisitionState) -> str:
    return "registration_activation" if state.get("campaigns_to_open") else "final_summary"


def _late_decision(deps: Dependencies) -> Graph:
    graph = StateGraph(AcquisitionState)
    names = ("registration_activation", "final_summary")
    for name in names:
        agent, function = _STEPS[name]
        graph.add_node(name, as_node(deps, agent, name, function, moves_run=False))
    for before, after in pairwise((START, *names, END)):
        graph.add_edge(before, after)
    return graph.compile()


def _learning(deps: Dependencies) -> Graph:
    graph = StateGraph(LearningState)
    name = "learning_analysis"
    graph.add_node(name, as_node(deps, "campaign", name, learning_analysis, moves_run=False))
    graph.add_edge(START, name)
    graph.add_edge(name, END)
    return graph.compile()
