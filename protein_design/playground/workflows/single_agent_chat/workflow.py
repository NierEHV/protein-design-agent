from __future__ import annotations

from collections.abc import Callable
from typing import Any, Optional, TypedDict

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
from .prompts import build_finalize_prompt, build_fallback_response


AGENT_NODE = "single_agent"
FINALIZER_NODE = "finalize"


class SingleAgentState(TypedDict, total=False):
    user_input: str
    specialist_answer: str
    assistant_message: str


def _compile_single_agent_app(
    workflow: WorkflowDefinition,
    agent: AgentDefinition,
    agent_node: Callable[[SingleAgentState], SingleAgentState],
    finalizer_node: Callable[[SingleAgentState], SingleAgentState] | None = None,
):
    builder = StateGraph(SingleAgentState)
    builder.add_node(AGENT_NODE, agent_node, metadata={"kind": "agent", "label": agent.name})
    if workflow.finalizer_enabled and finalizer_node is not None:
        builder.add_node(FINALIZER_NODE, finalizer_node, metadata={"kind": "final", "label": "Finalizer"})

    builder.add_edge(START, AGENT_NODE)
    if workflow.finalizer_enabled and finalizer_node is not None:
        builder.add_edge(AGENT_NODE, FINALIZER_NODE)
        builder.add_edge(FINALIZER_NODE, END)
    else:
        builder.add_edge(AGENT_NODE, END)
    return builder.compile()


def build_single_agent_graph(
    workflow: WorkflowDefinition,
    agents: list[AgentDefinition],
) -> WorkflowGraph:
    if not agents:
        return WorkflowGraph(nodes=[], edges=[])
    agent = agents[0]

    def noop(_: SingleAgentState) -> SingleAgentState:
        return {}

    app = _compile_single_agent_app(
        workflow, agent,
        agent_node=noop,
        finalizer_node=noop if workflow.finalizer_enabled else None,
    )
    return workflow_graph_from_compiled(app)


def run_single_agent_chat(
    store: PlaygroundStore,
    gateway: LLMGateway,
    workflow: WorkflowDefinition,
    user_input: str,
    history: list[dict] | None = None,
    on_event: Callable[[TraceEvent], None] | None = None,
) -> WorkflowRunResponse:
    agent: Optional[AgentDefinition] = None
    for agent_id in workflow.specialist_agent_ids:
        resolved = store.get_agent(agent_id)
        if resolved is not None:
            agent = resolved
            break
    if agent is None:
        raise ValueError("single_agent_chat requires 1 valid agent.")

    trace: list[TraceEvent] = []

    def push(items: list[TraceEvent], item: TraceEvent) -> None:
        items.append(item)
        if on_event is not None:
            on_event(item)

    on_tool_trace = make_tool_trace_hook(agent.name, agent.id, push, trace)

    push(trace, TraceEvent(
        type="run_started", title="Run Started",
        detail=f"Starting workflow: {workflow.name}",
        payload={"workflow_id": workflow.id, "workflow_type": workflow.type},
    ))

    def agent_node(state: SingleAgentState) -> SingleAgentState:
        push(trace, TraceEvent(
            type="node_entered", title="Enter Agent",
            detail=f"{agent.name} is generating the response.",
            payload={"node_id": AGENT_NODE, "agent_id": agent.id},
        ))
        result = gateway.run_agent(agent, state["user_input"], history=history, on_trace=on_tool_trace)
        specialist_answer = result["content"]
        push(trace, TraceEvent(
            type="message_generated", title="Agent Output",
            detail=f"{agent.name} generated an answer.",
            payload={"node_id": AGENT_NODE, "agent_id": agent.id, "preview": specialist_answer[:120]},
        ))
        push(trace, TraceEvent(
            type="node_exited", title="Exit Agent",
            detail=f"{agent.name} finished processing.",
            payload={"node_id": AGENT_NODE, "agent_id": agent.id},
        ))
        return {"specialist_answer": specialist_answer}

    def finalizer_node(state: SingleAgentState) -> SingleAgentState:
        push(trace, TraceEvent(
            type="node_entered", title="Enter Finalizer",
            detail="Finalizer is composing the final answer.",
            payload={"node_id": FINALIZER_NODE},
        ))
        try:
            prompt = build_finalize_prompt(
                user_input=state["user_input"],
                agent=agent,
                specialist_answer=state["specialist_answer"],
            )
            assistant_message = gateway.call_llm(prompt)
        except Exception:
            assistant_message = build_fallback_response(agent.name, state["specialist_answer"])
        push(trace, TraceEvent(
            type="node_exited", title="Exit Finalizer",
            detail="Finalizer finished.",
            payload={"node_id": FINALIZER_NODE},
        ))
        return {"assistant_message": assistant_message}

    app = _compile_single_agent_app(
        workflow, agent,
        agent_node=agent_node,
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
            route_agent_id=agent.id,
            route_agent_name=agent.name,
            route_reason="single_agent_chat",
            specialist_answer=specialist_answer or None,
            final_answer=assistant_message,
        ),
    )
