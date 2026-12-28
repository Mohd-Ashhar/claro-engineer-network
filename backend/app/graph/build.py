"""Assembles the acquisition workflow."""

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.graph.nodes.goal_parser import goal_parser
from app.graph.nodes.plan_confirmation import plan_confirmation
from app.graph.nodes.research_planner import research_planner
from app.graph.runtime import Agent, Dependencies, NodeFunction, as_node
from app.graph.state import STAGES, AcquisitionState

_STEPS: dict[str, tuple[Agent, NodeFunction]] = {
    "goal_parser": ("scout", goal_parser),
    "research_planner": ("scout", research_planner),
    "plan_confirmation": ("system", plan_confirmation),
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
