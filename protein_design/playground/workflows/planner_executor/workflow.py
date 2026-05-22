from __future__ import annotations

import json
import re
from collections.abc import Callable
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
    build_plan_tasks_prompt,
    build_router_prompt,
    build_finalize_prompt,
    build_fallback_response,
    fallback_plan_tasks,
    fallback_route_keyword,
    should_force_multi,
)


PLANNER_NODE = "planner_core"
VALIDATOR_NODE = "planner_validator"
DISPATCH_NODE = "task_dispatcher"
SYNTH_NODE = "synthesizer"


class PlannerState(TypedDict, total=False):
    user_input: str
    tasks: list[str]
    plan_source: str
    planning_round: int
    replan_required: bool
    task_index: int
    current_task: str
    current_worker_id: str
    current_worker_name: str
    current_route_reason: str
    task_reports: list[str]
    combined_report: str
    assistant_message: str


def _extract_tasks(user_input: str, max_tasks: int = 4) -> list[str]:
    return fallback_plan_tasks(user_input, max_tasks=max_tasks)


def _needs_replan(user_input: str, tasks: list[str]) -> bool:
    if len(tasks) >= 2:
        return False
    lowered = user_input.lower()
    multi_hints = (" and ", " also ", " then ", "同时", "另外", "并且", "然后", "接着", "最后")
    return any(hint in lowered for hint in multi_hints) or len(user_input.strip()) > 120


def _fallback_split_for_replan(user_input: str) -> list[str]:
    raw = user_input.strip()
    if len(raw) <= 36:
        return [raw]
    midpoint = len(raw) // 2
    return [raw[:midpoint].strip(), raw[midpoint:].strip()]


def _compile_planner_app(
    workflow: WorkflowDefinition,
    workers: list[AgentDefinition],
    planner_node: Callable[[PlannerState], PlannerState],
    validator_node: Callable[[PlannerState], PlannerState],
    dispatcher_node: Callable[[PlannerState], PlannerState],
    make_worker_node: Callable[[AgentDefinition], Callable[[PlannerState], PlannerState]],
    validator_next: Callable[[PlannerState], str],
    dispatch_next: Callable[[PlannerState], str],
    worker_next: Callable[[PlannerState], str],
    synth_node: Callable[[PlannerState], PlannerState] | None = None,
):
    builder = StateGraph(PlannerState)
    builder.add_node(PLANNER_NODE, planner_node, metadata={"kind": "logic", "label": "Planner Core"})
    builder.add_node(VALIDATOR_NODE, validator_node, metadata={"kind": "logic", "label": "Plan Validator"})
    builder.add_node(DISPATCH_NODE, dispatcher_node, metadata={"kind": "logic", "label": "Task Dispatcher"})
    for worker in workers:
        builder.add_node(worker.id, make_worker_node(worker), metadata={"kind": "agent", "label": worker.name})
    if workflow.finalizer_enabled and synth_node is not None:
        builder.add_node(SYNTH_NODE, synth_node, metadata={"kind": "final", "label": "Synthesizer"})

    builder.add_edge(START, PLANNER_NODE)
    builder.add_edge(PLANNER_NODE, VALIDATOR_NODE)
    builder.add_conditional_edges(VALIDATOR_NODE, validator_next, {
        PLANNER_NODE: PLANNER_NODE,
        DISPATCH_NODE: DISPATCH_NODE,
    })

    dispatch_targets = {worker.id: worker.id for worker in workers}
    if workflow.finalizer_enabled and synth_node is not None:
        dispatch_targets[SYNTH_NODE] = SYNTH_NODE
    else:
        dispatch_targets[END] = END
    builder.add_conditional_edges(DISPATCH_NODE, dispatch_next, dispatch_targets)

    for worker in workers:
        builder.add_conditional_edges(worker.id, worker_next, {DISPATCH_NODE: DISPATCH_NODE})

    if workflow.finalizer_enabled and synth_node is not None:
        builder.add_edge(SYNTH_NODE, END)

    return builder.compile()


def build_planner_graph(
    workflow: WorkflowDefinition,
    agents: list[AgentDefinition],
) -> WorkflowGraph:
    if len(agents) < 2:
        return WorkflowGraph(nodes=[], edges=[])
    default_worker = agents[0]

    def noop(_: PlannerState) -> PlannerState:
        return {}

    def noop_dispatch(_: PlannerState) -> PlannerState:
        return {"current_worker_id": default_worker.id}

    def make_noop_worker(_: AgentDefinition):
        return noop

    def validator_next(_: PlannerState) -> str:
        return DISPATCH_NODE

    def dispatch_next(state: PlannerState) -> str:
        return str(state.get("current_worker_id", default_worker.id))

    def worker_next(_: PlannerState) -> str:
        return DISPATCH_NODE

    app = _compile_planner_app(
        workflow, agents,
        planner_node=noop,
        validator_node=noop,
        dispatcher_node=noop_dispatch,
        make_worker_node=make_noop_worker,
        validator_next=validator_next,
        dispatch_next=dispatch_next,
        worker_next=worker_next,
        synth_node=noop if workflow.finalizer_enabled else None,
    )
    return workflow_graph_from_compiled(app)


def run_planner_executor(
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
        raise ValueError("planner_executor requires at least 2 valid agents.")

    worker_by_id = {w.id: w for w in workers}
    trace: list[TraceEvent] = []

    def push(items: list[TraceEvent], item: TraceEvent) -> None:
        items.append(item)
        if on_event is not None:
            on_event(item)

    push(trace, TraceEvent(
        type="run_started", title="Run Started",
        detail=f"Starting workflow: {workflow.name}",
        payload={"workflow_id": workflow.id, "workflow_type": workflow.type},
    ))

    # --- Planner node ---
    def planner_node(state: PlannerState) -> PlannerState:
        planning_round = int(state.get("planning_round", 0))
        is_replan = planning_round > 0
        push(trace, TraceEvent(
            type="node_entered",
            title="Re-enter Planner Core" if is_replan else "Enter Planner Core",
            detail="Planner core is revising the task plan." if is_replan else "Planner core is decomposing user request.",
            payload={"node_id": PLANNER_NODE},
        ))
        try:
            prompt = build_plan_tasks_prompt(state["user_input"], max_tasks=4, force_multi=is_replan, agents=workers)
            response = gateway.call_llm(prompt)
            match = re.search(r'\[.*\]', response, re.DOTALL)
            if match:
                tasks = json.loads(match.group())
                if isinstance(tasks, list) and tasks:
                    plan_source = "llm"
                else:
                    tasks = []
            else:
                tasks = []
        except Exception:
            tasks = []

        if not tasks:
            tasks = fallback_plan_tasks(state["user_input"])
            plan_source = "rule"
        if is_replan and len(tasks) < 2:
            tasks = _fallback_split_for_replan(state["user_input"])
            plan_source = "rule"

        push(trace, TraceEvent(
            type="state_updated",
            title="Revised Plan Created" if is_replan else "Draft Plan Created",
            detail=f"Planner drafted {len(tasks)} task(s).",
            payload={"node_id": PLANNER_NODE, "plan_source": plan_source, "tasks": tasks},
        ))
        push(trace, TraceEvent(
            type="node_exited", title="Exit Planner Core", detail="Plan produced.",
            payload={"node_id": PLANNER_NODE},
        ))
        return {"tasks": tasks, "plan_source": plan_source, "task_index": 0}

    # --- Validator node ---
    def validator_node(state: PlannerState) -> PlannerState:
        planning_round = int(state.get("planning_round", 0))
        tasks = state.get("tasks", [])
        push(trace, TraceEvent(
            type="node_entered",
            title="Re-enter Plan Validator" if planning_round > 0 else "Enter Plan Validator",
            detail="Validator is checking plan quality.",
            payload={"node_id": VALIDATOR_NODE},
        ))
        should_replan = planning_round == 0 and _needs_replan(state["user_input"], tasks)
        if should_replan:
            push(trace, TraceEvent(
                type="state_updated", title="Validation Failed",
                detail="Plan is too coarse, sending back to planner core for one revision.",
                payload={"node_id": VALIDATOR_NODE},
            ))
            push(trace, TraceEvent(
                type="route_selected", title="Replan Requested",
                detail="Validator routed plan back to planner core.",
                payload={"node_id": VALIDATOR_NODE, "next_node_id": PLANNER_NODE},
            ))
            push(trace, TraceEvent(
                type="node_exited", title="Exit Plan Validator",
                detail="Validation requested one revision.",
                payload={"node_id": VALIDATOR_NODE},
            ))
            return {"replan_required": True, "planning_round": planning_round + 1}
        push(trace, TraceEvent(
            type="state_updated", title="Validation Passed",
            detail="Plan approved. Ready for dispatch.",
            payload={"node_id": VALIDATOR_NODE},
        ))
        push(trace, TraceEvent(
            type="node_exited", title="Exit Plan Validator",
            detail="Validation completed.",
            payload={"node_id": VALIDATOR_NODE},
        ))
        return {"replan_required": False}

    # --- Dispatcher node ---
    def dispatcher_node(state: PlannerState) -> PlannerState:
        tasks = state.get("tasks", [])
        task_index = int(state.get("task_index", 0))
        if task_index >= len(tasks):
            terminal = SYNTH_NODE if workflow.finalizer_enabled else "end"
            push(trace, TraceEvent(
                type="node_entered", title="Enter Dispatcher",
                detail="Dispatcher is checking whether all tasks are complete.",
                payload={"node_id": DISPATCH_NODE},
            ))
            push(trace, TraceEvent(
                type="route_selected", title="Dispatch Complete",
                detail=f"Dispatcher routed to {terminal}.",
                payload={"node_id": DISPATCH_NODE, "next_node_id": terminal},
            ))
            push(trace, TraceEvent(
                type="node_exited", title="Exit Dispatcher",
                detail="No remaining tasks to assign.",
                payload={"node_id": DISPATCH_NODE},
            ))
            return {}

        task = tasks[task_index]
        human_index = task_index + 1
        push(trace, TraceEvent(
            type="node_entered", title="Enter Dispatcher",
            detail=f"Dispatcher is assigning task {human_index}.",
            payload={"node_id": DISPATCH_NODE, "task_index": human_index},
        ))
        try:
            prompt = build_router_prompt(task, workers)
            response = gateway.call_llm(prompt)
            parts = response.split("|", 1)
            routed_id = parts[0].strip()
            route_reason = parts[1].strip() if len(parts) > 1 else "Model default."
            if routed_id not in worker_by_id:
                raise ValueError(f"Worker {routed_id} not found")
        except Exception:
            fb = fallback_route_keyword(task, workers)
            if fb:
                routed_id, route_reason = fb
            else:
                routed_id = workers[0].id
                route_reason = "fallback: default to first worker"
        worker = worker_by_id[routed_id]
        push(trace, TraceEvent(
            type="route_selected", title="Task Assigned",
            detail=f"Task {human_index} routed to {worker.name}.",
            payload={"node_id": DISPATCH_NODE, "next_node_id": worker.id, "reason": route_reason, "task": task},
        ))
        push(trace, TraceEvent(
            type="node_exited", title="Exit Dispatcher",
            detail=f"Task {human_index} assignment completed.",
            payload={"node_id": DISPATCH_NODE},
        ))
        return {
            "current_task": task,
            "current_worker_id": worker.id,
            "current_worker_name": worker.name,
            "current_route_reason": route_reason,
        }

    # --- Worker node factory ---
    def make_worker_node(worker: AgentDefinition):
        on_tool_trace = make_tool_trace_hook(worker.name, worker.id, push, trace)

        def worker_node(state: PlannerState) -> PlannerState:
            task_index = int(state.get("task_index", 0))
            tasks = state.get("tasks", [])
            if task_index >= len(tasks):
                return {}

            human_index = task_index + 1
            push(trace, TraceEvent(
                type="node_entered", title="Enter Worker",
                detail=f"{worker.name} is working on task {human_index}.",
                payload={"node_id": worker.id, "task_index": human_index},
            ))

            prior_reports = list(state.get("task_reports", []))
            prior_text = "\n\n".join(prior_reports) if prior_reports else "None yet."
            worker_input = (
                f"Original user request:\n{state['user_input']}\n\n"
                f"What is already available from previous work:\n{prior_text}\n\n"
                f"Current task {human_index}:\n{state['current_task']}\n\n"
                "Execute the current task directly. This is an execution task, not a discussion task. "
                "Prefer tool actions over prose. Build on prior work when relevant.\n\n"
                "Hard rules:\n"
                "1. If the task involves files, directories, or generated artifacts, use filesystem tools to verify or create them before making claims.\n"
                "2. Do not guess whether a file or directory exists.\n"
                "3. If an expected file does not exist and the task requires it, create it.\n"
                "4. Do not replace a missing tool action with speculation.\n"
                "5. If you changed, created, or verified files, say exactly which paths were involved.\n"
                "6. Your result message must summarize concrete implemented behavior, not only visual or structural changes."
            )
            result = gateway.run_agent(worker, worker_input, history=history, on_trace=on_tool_trace)
            task_answer = result["content"]

            task_reports = prior_reports + [f"Task {human_index} by {worker.name}:\n{task_answer}"]
            push(trace, TraceEvent(
                type="message_generated", title="Worker Output",
                detail=f"{worker.name} finished task {human_index}.",
                payload={"node_id": worker.id, "preview": task_answer[:120]},
            ))
            push(trace, TraceEvent(
                type="node_exited", title="Exit Worker",
                detail=f"{worker.name} reported task {human_index}.",
                payload={"node_id": worker.id},
            ))

            next_index = task_index + 1
            push(trace, TraceEvent(
                type="route_selected", title="Return To Dispatcher",
                detail="Worker returned control to dispatcher.",
                payload={"node_id": worker.id, "next_node_id": DISPATCH_NODE, "task_index": human_index},
            ))
            return {
                "task_reports": task_reports,
                "task_index": next_index,
                "combined_report": "\n\n".join(task_reports),
            }
        return worker_node

    # --- Synthesizer node ---
    def synth_node(state: PlannerState) -> PlannerState:
        push(trace, TraceEvent(
            type="node_entered", title="Enter Synthesizer",
            detail="Synthesizer is composing the final answer from worker reports.",
            payload={"node_id": SYNTH_NODE},
        ))
        combined = state.get("combined_report", "")
        finalizer_worker = worker_by_id.get(state.get("current_worker_id", ""), workers[0])
        try:
            prompt = build_finalize_prompt(
                user_input=state["user_input"],
                agent=finalizer_worker,
                specialist_answer=combined,
            )
            assistant_message = gateway.call_llm(prompt)
        except Exception:
            assistant_message = build_fallback_response(finalizer_worker.name, combined)
        push(trace, TraceEvent(
            type="node_exited", title="Exit Synthesizer",
            detail="Synthesis completed.",
            payload={"node_id": SYNTH_NODE},
        ))
        return {"assistant_message": assistant_message}

    # --- Routing functions ---
    def validator_next(state: PlannerState) -> str:
        return PLANNER_NODE if bool(state.get("replan_required")) else DISPATCH_NODE

    def dispatch_next(state: PlannerState) -> str:
        task_index = int(state.get("task_index", 0))
        if task_index >= len(state.get("tasks", [])):
            return SYNTH_NODE if workflow.finalizer_enabled else END
        worker_id = str(state.get("current_worker_id", ""))
        return worker_id if worker_id in worker_by_id else workers[0].id

    def worker_next(state: PlannerState) -> str:  # noqa: ARG001
        return DISPATCH_NODE

    app = _compile_planner_app(
        workflow, workers,
        planner_node=planner_node,
        validator_node=validator_node,
        dispatcher_node=dispatcher_node,
        make_worker_node=make_worker_node,
        validator_next=validator_next,
        dispatch_next=dispatch_next,
        worker_next=worker_next,
        synth_node=synth_node if workflow.finalizer_enabled else None,
    )
    graph = workflow_graph_from_compiled(app)
    final_state = app.invoke({
        "user_input": user_input,
        "planning_round": 0,
        "task_index": 0,
        "task_reports": [],
    })

    combined_report = str(final_state.get("combined_report", ""))
    if not combined_report:
        combined_report = "\n\n".join(final_state.get("task_reports", []))
    assistant_message = str(final_state.get("assistant_message", combined_report)) if workflow.finalizer_enabled else combined_report

    push(trace, TraceEvent(
        type="run_finished", title="Run Finished", detail="Workflow completed.",
        payload={"workflow_id": workflow.id},
    ))

    plan_source = str(final_state.get("plan_source", ""))
    return WorkflowRunResponse(
        workflow_id=workflow.id,
        user_input=user_input,
        assistant_message=assistant_message,
        trace=trace,
        graph=graph,
        artifacts=RunArtifacts(
            route_agent_id=str(final_state.get("current_worker_id", "")),
            route_agent_name=str(final_state.get("current_worker_name", "")),
            route_reason=f"Planner source={plan_source}; approved {len(final_state.get('tasks', []))} task(s).",
            specialist_answer=combined_report or None,
            final_answer=assistant_message,
        ),
    )
