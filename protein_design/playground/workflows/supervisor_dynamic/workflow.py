from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from .. import make_tool_trace_hook
from ..langgraph_adapter import workflow_graph_from_compiled
from ...runtime import LLMGateway
from ...schemas import (
    AgentDefinition,
    RunArtifacts,
    TraceEvent,
    WorkflowDefinition,
    WorkflowGraph,
    WorkflowRunResponse,
)
from ...store import PlaygroundStore
from .prompts import (
    build_router_prompt,
    build_supervisor_review_prompt,
    build_finalize_prompt,
    build_fallback_response,
    fallback_route_keyword,
    fallback_supervisor_review_decision,
)


INTAKE_NODE = "supervisor_intake"
DELEGATION_NODE = "delegation_policy"
REVIEW_NODE = "supervisor_review"
FINALIZE_NODE = "finalize"


class SupervisorState(TypedDict, total=False):
    user_input: str
    max_cycles: int
    cycle: int
    workspace_dir: str
    artifacts: list[str]
    tool_evidence: list[str]
    current_focus_task: str
    current_worker_id: str
    current_worker_name: str
    current_route_reason: str
    reports: list[str]
    combined_report: str
    continue_loop: bool
    assistant_message: str


def _estimate_max_cycles(user_input: str) -> int:
    text = str(user_input or "").strip()
    if not text:
        return 2
    lowered = text.lower()
    if len(text) >= 180:
        return 5
    if any(t in lowered for t in ("compare", "tradeoff", "vs ", "step by step", "设计", "同时", "另外")):
        return 4
    return 3


def _derive_workspace_dir(artifacts: list[str]) -> str:
    cleaned = [str(item).strip().replace("\\", "/") for item in artifacts if str(item).strip()]
    if not cleaned:
        return ""
    parents: list[PurePosixPath] = []
    for item in cleaned:
        candidate = PurePosixPath(item)
        parents.append(candidate if item.endswith("/") else candidate.parent)
    if not parents:
        return ""
    common = parents[0]
    for parent in parents[1:]:
        prefix_parts: list[str] = []
        for left, right in zip(common.parts, parent.parts):
            if left != right:
                break
            prefix_parts.append(left)
        if not prefix_parts:
            return ""
        common = PurePosixPath(*prefix_parts)
    common_text = common.as_posix().strip()
    return "" if common_text in {"", "."} else common_text


def _workspace_context_text(workspace_dir: str, artifacts: list[str]) -> str:
    lines = "\n".join(f"- {item}" for item in artifacts[-8:]) if artifacts else "(none yet)"
    return (
        f"Shared workspace directory: {workspace_dir or '(not confirmed yet)'}\n"
        f"Known artifacts:\n{lines}"
    )


def _compile_supervisor_app(
    workflow: WorkflowDefinition,
    workers: list[AgentDefinition],
    intake_node: Callable[[SupervisorState], SupervisorState],
    delegation_node: Callable[[SupervisorState], SupervisorState],
    make_worker_node: Callable[[AgentDefinition], Callable[[SupervisorState], SupervisorState]],
    review_node: Callable[[SupervisorState], SupervisorState],
    delegation_next: Callable[[SupervisorState], str],
    review_next: Callable[[SupervisorState], str],
    finalize_node: Callable[[SupervisorState], SupervisorState] | None = None,
):
    builder = StateGraph(SupervisorState)
    builder.add_node(INTAKE_NODE, intake_node, metadata={"kind": "logic", "label": "Supervisor Intake"})
    builder.add_node(DELEGATION_NODE, delegation_node, metadata={"kind": "logic", "label": "Delegation Policy"})
    for worker in workers:
        builder.add_node(worker.id, make_worker_node(worker), metadata={"kind": "agent", "label": worker.name})
    builder.add_node(REVIEW_NODE, review_node, metadata={"kind": "logic", "label": "Supervisor Review"})
    if workflow.finalizer_enabled and finalize_node is not None:
        builder.add_node(FINALIZE_NODE, finalize_node, metadata={"kind": "final", "label": "Finalizer"})

    builder.add_edge(START, INTAKE_NODE)
    builder.add_edge(INTAKE_NODE, DELEGATION_NODE)
    builder.add_conditional_edges(DELEGATION_NODE, delegation_next, {w.id: w.id for w in workers})
    for worker in workers:
        builder.add_edge(worker.id, REVIEW_NODE)

    if workflow.finalizer_enabled and finalize_node is not None:
        builder.add_conditional_edges(REVIEW_NODE, review_next, {
            DELEGATION_NODE: DELEGATION_NODE,
            FINALIZE_NODE: FINALIZE_NODE,
        })
        builder.add_edge(FINALIZE_NODE, END)
    else:
        builder.add_conditional_edges(REVIEW_NODE, review_next, {
            DELEGATION_NODE: DELEGATION_NODE,
            END: END,
        })

    return builder.compile()


def build_supervisor_graph(
    workflow: WorkflowDefinition,
    agents: list[AgentDefinition],
) -> WorkflowGraph:
    if len(agents) < 2:
        return WorkflowGraph(nodes=[], edges=[])
    default_worker = agents[0]

    def noop(_: SupervisorState) -> SupervisorState:
        return {}

    def noop_delegation(_: SupervisorState) -> SupervisorState:
        return {"current_worker_id": default_worker.id}

    def make_noop_worker(_: AgentDefinition):
        return noop

    def delegation_next(state: SupervisorState) -> str:
        return str(state.get("current_worker_id", default_worker.id))

    def review_next(_: SupervisorState) -> str:
        return FINALIZE_NODE if workflow.finalizer_enabled else END

    app = _compile_supervisor_app(
        workflow, agents,
        intake_node=noop,
        delegation_node=noop_delegation,
        make_worker_node=make_noop_worker,
        review_node=noop,
        delegation_next=delegation_next,
        review_next=review_next,
        finalize_node=noop if workflow.finalizer_enabled else None,
    )
    return workflow_graph_from_compiled(app)


def run_supervisor_dynamic(
    store: PlaygroundStore,
    gateway: LLMGateway,
    workflow: WorkflowDefinition,
    user_input: str,
    history: list[dict] | None = None,
    on_event: Callable[[TraceEvent], None] | None = None,
) -> WorkflowRunResponse:
    workers: list[AgentDefinition] = []
    for agent_id in workflow.specialist_agent_ids:
        a = store.get_agent(agent_id)
        if a is not None:
            workers.append(a)
    if len(workers) < 2:
        raise ValueError("supervisor_dynamic requires at least 2 valid agents.")

    worker_by_id = {w.id: w for w in workers}
    trace: list[TraceEvent] = []
    tool_evidence: list[str] = []
    latest_tool_artifacts: dict[str, dict[str, Any]] = {}

    def push(items: list[TraceEvent], item: TraceEvent) -> None:
        items.append(item)
        if on_event is not None:
            on_event(item)

    push(trace, TraceEvent(
        type="run_started", title="Run Started",
        detail=f"Starting workflow: {workflow.name}",
        payload={"workflow_id": workflow.id, "workflow_type": workflow.type},
    ))

    # --- Intake node ---
    def intake_node(state: SupervisorState) -> SupervisorState:
        push(trace, TraceEvent(
            type="node_entered", title="Enter Supervisor Intake",
            detail="Supervisor intake is parsing user goals.",
            payload={"node_id": INTAKE_NODE},
        ))
        max_cycles = _estimate_max_cycles(state["user_input"])
        push(trace, TraceEvent(
            type="state_updated", title="Intake Completed",
            detail=f"Supervisor initialized dynamic loop (max {max_cycles} cycle(s)).",
            payload={"node_id": INTAKE_NODE, "max_cycles": max_cycles},
        ))
        push(trace, TraceEvent(
            type="node_exited", title="Exit Supervisor Intake",
            detail="Delegation can begin.",
            payload={"node_id": INTAKE_NODE},
        ))
        return {
            "max_cycles": max_cycles, "cycle": 0,
            "workspace_dir": "", "artifacts": [], "tool_evidence": [],
            "current_focus_task": state["user_input"], "reports": [],
        }

    # --- Delegation node ---
    def delegation_node(state: SupervisorState) -> SupervisorState:
        cycle = int(state.get("cycle", 0)) + 1
        focus_task = str(state.get("current_focus_task") or state["user_input"]).strip() or state["user_input"]
        workspace_dir = str(state.get("workspace_dir") or "").strip()
        artifacts = [str(item).strip() for item in (state.get("artifacts") or []) if str(item).strip()]
        wc = _workspace_context_text(workspace_dir, artifacts)
        reports = list(state.get("reports", []))
        reports_block = "\n".join(reports) if reports else "(none yet)"

        push(trace, TraceEvent(
            type="node_entered", title="Enter Delegation Policy",
            detail=f"Supervisor is selecting worker for cycle {cycle}.",
            payload={"node_id": DELEGATION_NODE, "cycle": cycle},
        ))
        routing_input = (
            f"{focus_task}\n\n"
            f"Original user request:\n{state['user_input']}\n\n"
            f"Shared workspace context:\n{wc}\n\n"
            f"Completed reports so far:\n{reports_block}\n\n"
            "Select the worker whose responsibility best matches the current task."
        )
        try:
            prompt = build_router_prompt(routing_input, workers)
            response = gateway.call_llm(prompt)
            parts = response.split("|", 1)
            routed_id = parts[0].strip()
            route_reason = parts[1].strip() if len(parts) > 1 else "Model default."
            if routed_id not in worker_by_id:
                raise ValueError(f"Worker {routed_id} not found")
        except Exception:
            fb = fallback_route_keyword(routing_input, workers)
            if fb:
                routed_id, route_reason = fb
            else:
                routed_id = workers[0].id
                route_reason = "fallback: default to first worker"
        worker = worker_by_id[routed_id]
        push(trace, TraceEvent(
            type="route_selected", title="Worker Delegated",
            detail=f"Delegation selected {worker.name}.",
            payload={"node_id": DELEGATION_NODE, "next_node_id": worker.id, "cycle": cycle, "reason": route_reason},
        ))
        push(trace, TraceEvent(
            type="node_exited", title="Exit Delegation Policy",
            detail=f"Delegation finished for cycle {cycle}.",
            payload={"node_id": DELEGATION_NODE, "cycle": cycle},
        ))
        return {
            "cycle": cycle, "current_focus_task": focus_task,
            "current_worker_id": worker.id, "current_worker_name": worker.name,
            "current_route_reason": route_reason,
        }

    # --- Worker node factory ---
    def make_worker_node(worker: AgentDefinition):
        on_tool_trace = make_tool_trace_hook(worker.name, worker.id, push, trace)

        def worker_node(state: SupervisorState) -> SupervisorState:
            cycle = int(state.get("cycle", 0))
            push(trace, TraceEvent(
                type="node_entered", title="Enter Worker",
                detail=f"{worker.name} is handling cycle {cycle}.",
                payload={"node_id": worker.id, "cycle": cycle},
            ))
            reports = list(state.get("reports", []))
            completed = "\n".join(reports) if reports else "(none yet)"
            workspace_dir = str(state.get("workspace_dir") or "").strip()
            artifacts = [str(item).strip() for item in (state.get("artifacts") or []) if str(item).strip()]
            wc = _workspace_context_text(workspace_dir, artifacts)
            worker_input = (
                f"Original user request:\n{state['user_input']}\n\n"
                f"Shared workspace context:\n{wc}\n\n"
                f"Current focus task (cycle {cycle}):\n{state['current_focus_task']}\n\n"
                f"Completed reports so far:\n{completed}\n\n"
                "Execute the current focus task directly.\n"
                "Keep using the shared workspace directory when it is confirmed.\n"
                "Prefer directly creating or writing instead of repeatedly inspecting.\n"
                "When you create or change files, report the exact directory and file paths."
            )
            result = gateway.run_agent(worker, worker_input, history=history, on_trace=on_tool_trace)
            worker_answer = result["content"]
            reports.append(f"Cycle {cycle} by {worker.name}:\n{worker_answer}")

            push(trace, TraceEvent(
                type="message_generated", title="Worker Output",
                detail=f"{worker.name} completed cycle {cycle}.",
                payload={"node_id": worker.id, "cycle": cycle, "preview": worker_answer[:120]},
            ))
            push(trace, TraceEvent(
                type="node_exited", title="Exit Worker",
                detail=f"{worker.name} returned control to supervisor.",
                payload={"node_id": worker.id, "cycle": cycle},
            ))

            latest = latest_tool_artifacts.get(worker.id, {})
            next_workspace = workspace_dir
            output_dir = str(latest.get("output_dir") or "").strip()
            if output_dir:
                next_workspace = output_dir
            next_artifacts = [str(item).strip() for item in (state.get("artifacts") or []) if str(item).strip()]
            for item in latest.get("generated_files") or []:
                path_text = str(item).strip()
                if path_text and path_text not in next_artifacts:
                    next_artifacts.append(path_text)
            if not next_workspace:
                next_workspace = _derive_workspace_dir(next_artifacts)

            return {
                "reports": reports,
                "combined_report": "\n\n".join(reports),
                "tool_evidence": list(tool_evidence),
                "workspace_dir": next_workspace,
                "artifacts": next_artifacts,
            }
        return worker_node

    # --- Review node ---
    def review_node(state: SupervisorState) -> SupervisorState:
        cycle = int(state.get("cycle", 0))
        max_cycles = int(state.get("max_cycles", 2))
        reports = list(state.get("reports", []))
        push(trace, TraceEvent(
            type="node_entered", title="Enter Supervisor Review",
            detail=f"Supervisor is reviewing cycle {cycle}.",
            payload={"node_id": REVIEW_NODE, "cycle": cycle},
        ))

        workspace_dir = str(state.get("workspace_dir") or "").strip()
        artifacts = [str(item).strip() for item in (state.get("artifacts") or []) if str(item).strip()]
        evidence = list(state.get("tool_evidence", tool_evidence))
        wc = _workspace_context_text(workspace_dir, artifacts)

        if not artifacts and cycle < max_cycles:
            next_focus = (
                "Create or update the requested deliverable in the shared workspace. "
                f"{wc}. Use filesystem tools to produce concrete files and report exact paths."
            )
            push(trace, TraceEvent(
                type="state_updated", title="Review Decision",
                detail="Supervisor decided to continue until concrete artifacts exist.",
                payload={"node_id": REVIEW_NODE, "cycle": cycle, "next_focus_task": next_focus},
            ))
            push(trace, TraceEvent(
                type="route_selected", title="Loop Continue",
                detail="Supervisor routed back to delegation policy.",
                payload={"node_id": REVIEW_NODE, "next_node_id": DELEGATION_NODE, "cycle": cycle},
            ))
            push(trace, TraceEvent(
                type="node_exited", title="Exit Supervisor Review",
                detail="Continue to next delegation cycle.",
                payload={"node_id": REVIEW_NODE, "cycle": cycle},
            ))
            return {"continue_loop": True, "current_focus_task": next_focus}

        review_reports = [
            *reports,
            (
                "Supervisor shared workspace state:\n"
                f"{wc}\nTool evidence:\n"
                + ("\n".join(evidence[-8:]) if evidence else "(none yet)")
            ),
        ]
        try:
            prompt = build_supervisor_review_prompt(
                user_input=state["user_input"],
                reports=review_reports,
                cycle=cycle,
                max_cycles=max_cycles,
            )
            response = gateway.call_llm(prompt)
            parsed = json.loads(response)
            should_continue = bool(parsed.get("continue", False))
            next_focus = str(parsed.get("next_focus_task", ""))
            review_reason = str(parsed.get("reason", "Supervisor decision from model."))
            if should_continue and not next_focus.strip():
                next_focus = "Refine missing constraints, risks, and acceptance criteria."
        except Exception as exc:
            should_continue, next_focus, review_reason = fallback_supervisor_review_decision(
                user_input=state["user_input"], reports=review_reports,
                cycle=cycle, max_cycles=max_cycles,
            )
            review_reason = f"{review_reason} (fallback: {exc})"

        if should_continue:
            push(trace, TraceEvent(
                type="state_updated", title="Review Decision",
                detail="Supervisor decided to continue delegation.",
                payload={"node_id": REVIEW_NODE, "cycle": cycle, "reason": review_reason, "next_focus_task": next_focus},
            ))
            push(trace, TraceEvent(
                type="route_selected", title="Loop Continue",
                detail="Supervisor routed back to delegation policy.",
                payload={"node_id": REVIEW_NODE, "next_node_id": DELEGATION_NODE, "cycle": cycle},
            ))
            push(trace, TraceEvent(
                type="node_exited", title="Exit Supervisor Review",
                detail="Continue to next delegation cycle.",
                payload={"node_id": REVIEW_NODE, "cycle": cycle},
            ))
            return {"continue_loop": True, "current_focus_task": next_focus or state["user_input"]}

        terminal = FINALIZE_NODE if workflow.finalizer_enabled else "end"
        push(trace, TraceEvent(
            type="state_updated", title="Review Decision",
            detail="Supervisor decided current result is sufficient to finish.",
            payload={"node_id": REVIEW_NODE, "cycle": cycle, "reason": review_reason},
        ))
        push(trace, TraceEvent(
            type="route_selected", title="Loop Exit",
            detail=f"Supervisor routed to {terminal}.",
            payload={"node_id": REVIEW_NODE, "next_node_id": terminal, "cycle": cycle},
        ))
        push(trace, TraceEvent(
            type="node_exited", title="Exit Supervisor Review",
            detail="Supervisor review finished.",
            payload={"node_id": REVIEW_NODE, "cycle": cycle},
        ))
        return {"continue_loop": False, "current_focus_task": next_focus or state["user_input"]}

    # --- Finalizer node ---
    def finalize_node(state: SupervisorState) -> SupervisorState:
        push(trace, TraceEvent(
            type="node_entered", title="Enter Finalizer",
            detail="Finalizer is composing final response from supervisor loop reports.",
            payload={"node_id": FINALIZE_NODE},
        ))
        finalizer_worker = worker_by_id.get(state.get("current_worker_id", ""), workers[0])
        combined = state.get("combined_report", "")
        evidence_block = "\n".join(list(state.get("tool_evidence", tool_evidence))[-8:]) if state.get("tool_evidence") else "(none yet)"
        specialist_answer = (
            f"{combined}\n\n"
            "Shared workspace context:\n"
            f"{_workspace_context_text(str(state.get('workspace_dir') or '').strip(), list(state.get('artifacts') or []))}\n\n"
            f"Tool evidence:\n{evidence_block}"
        ).strip()
        try:
            prompt = build_finalize_prompt(
                user_input=state["user_input"],
                agent=finalizer_worker,
                specialist_answer=specialist_answer,
            )
            assistant_message = gateway.call_llm(prompt)
        except Exception:
            assistant_message = build_fallback_response(finalizer_worker.name, specialist_answer)
        push(trace, TraceEvent(
            type="node_exited", title="Exit Finalizer",
            detail="Finalizer completed.",
            payload={"node_id": FINALIZE_NODE},
        ))
        return {"assistant_message": assistant_message}

    def review_next(state: SupervisorState) -> str:
        return DELEGATION_NODE if bool(state.get("continue_loop")) else (FINALIZE_NODE if workflow.finalizer_enabled else END)

    def delegation_next(state: SupervisorState) -> str:
        worker_id = str(state.get("current_worker_id", ""))
        return worker_id if worker_id in worker_by_id else workers[0].id

    app = _compile_supervisor_app(
        workflow, workers,
        intake_node=intake_node,
        delegation_node=delegation_node,
        make_worker_node=make_worker_node,
        review_node=review_node,
        delegation_next=delegation_next,
        review_next=review_next,
        finalize_node=finalize_node if workflow.finalizer_enabled else None,
    )
    graph = workflow_graph_from_compiled(app)
    final_state = app.invoke({"user_input": user_input})

    specialist_answer = str(final_state.get("combined_report", ""))
    assistant_message = str(final_state.get("assistant_message", specialist_answer)) if workflow.finalizer_enabled else specialist_answer

    push(trace, TraceEvent(
        type="run_finished", title="Run Finished", detail="Workflow completed.",
        payload={"workflow_id": workflow.id},
    ))

    return WorkflowRunResponse(
        workflow_id=workflow.id,
        user_input=user_input,
        assistant_message=assistant_message,
        trace=trace,
        graph=graph,
        artifacts=RunArtifacts(
            route_agent_id=str(final_state.get("current_worker_id", "")),
            route_agent_name=str(final_state.get("current_worker_name", "")),
            route_reason=f"Supervisor loop finished after {int(final_state.get('cycle', 0))} cycle(s).",
            specialist_answer=specialist_answer or None,
            final_answer=assistant_message,
        ),
    )
