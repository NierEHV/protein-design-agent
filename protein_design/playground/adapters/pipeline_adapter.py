from __future__ import annotations
"""Pipeline adapter: wraps the existing DAG pipeline as LangGraph-compatible nodes.

Converts the existing Pipeline (DAG with Kahn topological sort) into
a representation that can be visualized as a WorkflowGraph in the frontend
and executed as LangGraph-style nodes with trace events.

This adapter does NOT replace the pipeline engine — it wraps it for UI/agent
integration while preserving the existing computational correctness.
"""

from typing import Any

from protein_design.core.constants import EventType, StageStatus
from protein_design.pipeline.engine import Pipeline, PipelineStage
from .skill_adapter import build_skill_registry, get_openai_tools


def pipeline_to_graph(pipeline: Pipeline) -> dict[str, Any]:
    """Convert a Pipeline DAG to WorkflowGraph (nodes + edges).

    Maps each PipelineStage to a workflow node and each dependency
    to a directed edge. Loopback rules become conditional edges.
    """
    nodes: list[dict] = [
        {
            "id": "start",
            "label": "Start",
            "kind": "start",
        },
    ]

    edges: list[dict] = []

    # Map pipeline stages to workflow nodes
    prev_node_id = "start"
    for stage in pipeline.stages:
        node_id = f"stage_{stage.name}"
        nodes.append({
            "id": node_id,
            "label": _stage_label(stage.name),
            "kind": "logic",
            "parent_id": None,
        })
        edges.append({
            "source": prev_node_id,
            "target": node_id,
            "label": None,
        })
        prev_node_id = node_id

    # Add end node
    nodes.append({
        "id": "end",
        "label": "Complete",
        "kind": "end",
    })
    edges.append({
        "source": prev_node_id,
        "target": "end",
        "label": None,
    })

    # Add loopback conditional edges
    for rule in pipeline.loopback_rules:
        source_id = f"stage_{rule.source_stage}"
        target_id = f"stage_{rule.target_stage}"
        edges.append({
            "source": source_id,
            "target": target_id,
            "label": f"Loopback: {rule.condition}",
        })

    return {"nodes": nodes, "edges": edges}


def pipeline_events_to_trace(stage_events: list[dict]) -> list[dict]:
    """Convert pipeline stage events (from PipelineEvent) to trace events."""
    trace: list[dict] = []
    for evt in stage_events:
        event_type = evt.get("type", "")
        trace.append({
            "type": _map_event_type(event_type),
            "title": evt.get("stage", evt.get("type", "")),
            "detail": evt.get("message", ""),
            "payload": {
                "stage_name": evt.get("stage", ""),
                "event_type": event_type,
                "payload": evt.get("payload", {}),
            },
        })
    return trace


def generate_pipeline_graph_for_design_type(design_type: str) -> dict[str, Any]:
    """Generate a representative pipeline graph for a design type.

    Used by the frontend to preview the pipeline DAG before execution.
    """
    stages = [
        {"name": "backbone", "label": "Backbone Generation", "icon": "bone"},
        {"name": "sequence", "label": "Sequence Design", "icon": "dna"},
        {"name": "validation", "label": "Structure Validation", "icon": "microscope"},
        {"name": "screening", "label": "Screening & Ranking", "icon": "chart"},
    ]

    nodes = [{"id": "start", "label": "Start", "kind": "start"}]
    edges = []
    prev_id = "start"

    for s in stages:
        node_id = f"stage_{s['name']}"
        nodes.append({
            "id": node_id,
            "label": s["label"],
            "kind": "logic",
        })
        edges.append({"source": prev_id, "target": node_id, "label": None})
        prev_id = node_id

    nodes.append({"id": "end", "label": "Complete", "kind": "end"})
    edges.append({"source": prev_id, "target": "end", "label": None})

    # Loopback: screening -> backbone if pass rate insufficient
    edges.append({
        "source": "stage_screening",
        "target": "stage_backbone",
        "label": "Retry if pass < 5",
    })

    return {"nodes": nodes, "edges": edges}


def _stage_label(name: str) -> str:
    labels = {
        "backbone": "Backbone Generation",
        "sequence": "Sequence Design",
        "validation": "Structure Validation",
        "screening": "Screening & Ranking",
    }
    return labels.get(name, name.replace("_", " ").title())


def _map_event_type(event_type: str) -> str:
    if "started" in event_type:
        return "node_entered"
    elif "completed" in event_type:
        return "node_exited"
    elif "progress" in event_type:
        return "state_updated"
    elif "failed" in event_type:
        return "state_updated"
    elif "pipeline_started" in event_type:
        return "run_started"
    elif "pipeline_completed" in event_type:
        return "run_finished"
    elif "loopback" in event_type:
        return "state_updated"
    return "state_updated"
