from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from .nodes import (
    analyze_historical_tracking,
    confirm_rules,
    export_event_document,
    generate_new_tracking,
    parse_inputs,
    save_summary,
    validate_and_export,
)
from .state import TrackingGenState


def build_graph():
    workflow = StateGraph(TrackingGenState)

    workflow.add_node("parse_inputs", parse_inputs)
    workflow.add_node("analyze_historical_tracking", analyze_historical_tracking)
    workflow.add_node("confirm_rules", confirm_rules)
    workflow.add_node("generate_new_tracking", generate_new_tracking)
    workflow.add_node("validate_and_export", validate_and_export)
    workflow.add_node("export_event_document", export_event_document)
    workflow.add_node("save_summary", save_summary)

    workflow.add_edge(START, "parse_inputs")
    workflow.add_edge("parse_inputs", "analyze_historical_tracking")
    workflow.add_edge("analyze_historical_tracking", "confirm_rules")
    workflow.add_edge("confirm_rules", "generate_new_tracking")
    workflow.add_edge("generate_new_tracking", "validate_and_export")
    workflow.add_edge("validate_and_export", "export_event_document")
    workflow.add_edge("export_event_document", "save_summary")
    workflow.add_edge("save_summary", END)

    return workflow.compile()
