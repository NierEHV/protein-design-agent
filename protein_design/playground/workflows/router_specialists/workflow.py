from __future__ import annotations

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
    build_router_prompt,
    build_finalize_prompt,
    build_fallback_response,
    fallback_route_keyword,
)


ROUTER_NODE = "router"
FINALIZER_NODE = "finalize"


class RouterState(TypedDict, total=False):
    user_input: str
    selected_agent_id: str
    selected_agent_name: str
    route_reason: str
    specialist_answer: str
    assistant_message: str


def _compile_router_app(
    workflow: WorkflowDefinition,
    agents: list[AgentDefinition],
    router_node: Callable[[RouterState], RouterState],
    make_specialist_node: Callable[[AgentDefinition], Callable[[RouterState], RouterState]],
    route_next: Callable[[RouterState], str],
    finalizer_node: Callable[[RouterState], RouterState] | None = None,
):
    builder = StateGraph(RouterState)
    builder.add_node(ROUTER_NODE, router_node, metadata={"kind": "logic", "label": "Router"})
    for agent in agents:
        builder.add_node(agent.id, make_specialist_node(agent), metadata={"kind": "agent", "label": agent.name})
    if workflow.finalizer_enabled and finalizer_node is not None:
        builder.add_node(FINALIZER_NODE, finalizer_node, metadata={"kind": "final", "label": "Finalizer"})

    builder.add_edge(START, ROUTER_NODE)
    builder.add_conditional_edges(ROUTER_NODE, route_next, {a.id: a.id for a in agents})
    for agent in agents:
        if workflow.finalizer_enabled and finalizer_node is not None:
            builder.add_edge(agent.id, FINALIZER_NODE)
        else:
            builder.add_edge(agent.id, END)
    if workflow.finalizer_enabled and finalizer_node is not None:
        builder.add_edge(FINALIZER_NODE, END)

    return builder.compile()


def build_router_graph(
    workflow: WorkflowDefinition,
    agents: list[AgentDefinition],
) -> WorkflowGraph:
    if not agents:
        return WorkflowGraph(nodes=[], edges=[])
    default_agent = agents[0]

    def noop_router(_: RouterState) -> RouterState:
        return {"selected_agent_id": default_agent.id, "selected_agent_name": default_agent.name, "route_reason": "graph_preview"}

    def make_noop_specialist(_: AgentDefinition):
        def specialist(_: RouterState) -> RouterState:
            return {}
        return specialist

    def route_next(state: RouterState) -> str:
        return str(state.get("selected_agent_id", default_agent.id))

    app = _compile_router_app(
        workflow, agents,
        router_node=noop_router,
        make_specialist_node=make_noop_specialist,
        route_next=route_next,
        finalizer_node=(lambda _: {}) if workflow.finalizer_enabled else None,
    )
    return workflow_graph_from_compiled(app)


def run_router_specialists(
    store: PlaygroundStore,
    gateway: LLMGateway,
    workflow: WorkflowDefinition,
    user_input: str,
    history: list[dict] | None = None,
    on_event: Callable[[TraceEvent], None] | None = None,
) -> WorkflowRunResponse:
    agents: list[AgentDefinition] = []
    for agent_id in workflow.specialist_agent_ids:
        a = store.get_agent(agent_id)
        if a is not None:
            agents.append(a)
    if not agents:
        raise ValueError("This workflow has no valid specialist agents.")

    agent_by_id = {a.id: a for a in agents}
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

    def router_node(state: RouterState) -> RouterState:
        push(trace, TraceEvent(
            type="node_entered", title="Enter Router",
            detail="Router is selecting the best specialist.",
            payload={"node_id": ROUTER_NODE},
        ))
        try:
            prompt = build_router_prompt(state["user_input"], agents)
            response = gateway.call_llm(prompt)
            parts = response.split("|", 1)
            route_agent_id = parts[0].strip()
            route_reason = parts[1].strip() if len(parts) > 1 else "Model default."
            if route_agent_id not in agent_by_id:
                raise ValueError(f"Agent {route_agent_id} not found")
        except Exception:
            fb = fallback_route_keyword(state["user_input"], agents)
            if fb:
                route_agent_id, route_reason = fb
            else:
                route_agent_id = agents[0].id
                route_reason = "fallback: default to first agent"

        selected = agent_by_id[route_agent_id]
        push(trace, TraceEvent(
            type="route_selected", title="Route Selected",
            detail=f"Router selected {selected.name}",
            payload={"node_id": ROUTER_NODE, "next_node_id": selected.id, "reason": route_reason},
        ))
        push(trace, TraceEvent(
            type="node_exited", title="Exit Router",
            detail=f"Routing finished. Next: {selected.name}",
            payload={"node_id": ROUTER_NODE},
        ))
        return {"selected_agent_id": selected.id, "selected_agent_name": selected.name, "route_reason": route_reason}

    def make_specialist_node(agent: AgentDefinition):
        on_tool_trace = make_tool_trace_hook(agent.name, agent.id, push, trace)

        def specialist_node(state: RouterState) -> RouterState:
            push(trace, TraceEvent(
                type="node_entered", title="Enter Specialist",
                detail=f"{agent.name} is generating the response.",
                payload={"node_id": agent.id, "agent_id": agent.id},
            ))
            result = gateway.run_agent(agent, state["user_input"], history=history, on_trace=on_tool_trace)
            specialist_answer = result["content"]
            push(trace, TraceEvent(
                type="message_generated", title="Specialist Output",
                detail=f"{agent.name} generated an answer.",
                payload={"node_id": agent.id, "preview": specialist_answer[:120]},
            ))
            push(trace, TraceEvent(
                type="node_exited", title="Exit Specialist",
                detail=f"{agent.name} finished processing.",
                payload={"node_id": agent.id},
            ))
            return {"specialist_answer": specialist_answer}
        return specialist_node

    def route_next(state: RouterState) -> str:
        selected = str(state.get("selected_agent_id", ""))
        return selected if selected in agent_by_id else agents[0].id

    def finalizer_node(state: RouterState) -> RouterState:
        selected_agent = agent_by_id.get(state["selected_agent_id"], agents[0])
        push(trace, TraceEvent(
            type="node_entered", title="Enter Finalizer",
            detail="Finalizer is composing the final answer.",
            payload={"node_id": FINALIZER_NODE},
        ))
        try:
            prompt = build_finalize_prompt(
                user_input=state["user_input"],
                agent=selected_agent,
                specialist_answer=state["specialist_answer"],
            )
            assistant_message = gateway.call_llm(prompt)
        except Exception:
            assistant_message = build_fallback_response(selected_agent.name, state["specialist_answer"])
        push(trace, TraceEvent(
            type="node_exited", title="Exit Finalizer",
            detail="Finalizer finished.",
            payload={"node_id": FINALIZER_NODE},
        ))
        return {"assistant_message": assistant_message}

    app = _compile_router_app(
        workflow, agents,
        router_node=router_node,
        make_specialist_node=make_specialist_node,
        route_next=route_next,
        finalizer_node=finalizer_node if workflow.finalizer_enabled else None,
    )
    graph = workflow_graph_from_compiled(app)
    final_state = app.invoke({"user_input": user_input})

    specialist_answer = str(final_state.get("specialist_answer", ""))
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
            route_agent_id=str(final_state.get("selected_agent_id", "")),
            route_agent_name=str(final_state.get("selected_agent_name", "")),
            route_reason=str(final_state.get("route_reason", "")),
            specialist_answer=specialist_answer or None,
            final_answer=assistant_message,
        ),
    )
