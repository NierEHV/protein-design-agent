from __future__ import annotations

import json
import queue
import threading
from collections.abc import Callable
from typing import Any, List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from .deps import gateway, settings_bridge, store
from .schemas import (
    AgentDefinition,
    AgentDefinitionCreate,
    AgentDefinitionUpdate,
    AppSettings,
    Conversation,
    ConversationCreate,
    ConversationDetail,
    EnvVarEntry,
    SkillDefinition,
    SkillDefinitionCreate,
    TraceEvent,
    WorkflowDefinition,
    WorkflowDefinitionCreate,
    WorkflowDefinitionUpdate,
    WorkflowGraph,
    WorkflowRunRequest,
    WorkflowRunResponse,
)

router = APIRouter(prefix="/api")


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

@router.get("/settings", response_model=AppSettings)
def get_app_settings() -> AppSettings:
    settings_bridge.load(store)
    return AppSettings(
        model_profiles=settings_bridge.model_profiles,
        active_model_profile_id=settings_bridge.active_model_profile_id,
        env_vars=[EnvVarEntry(key=e.get("key", ""), value=e.get("value", ""))
                   for e in settings_bridge.env_vars],
        env_path=settings_bridge.env_path,
    )


@router.put("/settings", response_model=AppSettings)
def update_app_settings(payload: AppSettings) -> AppSettings:
    settings_bridge.model_profiles = payload.model_profiles
    settings_bridge.active_model_profile_id = payload.active_model_profile_id
    settings_bridge.env_vars = [e.model_dump() for e in payload.env_vars]
    settings_bridge.env_path = payload.env_path
    settings_bridge.save()
    settings_bridge.apply_env_vars()
    gateway.refresh_client()
    return get_app_settings()


# ---------------------------------------------------------------------------
# Workflow Templates
# ---------------------------------------------------------------------------

@router.get("/workflow-templates")
def list_workflow_templates():
    return store.get_workflow_templates()


# ---------------------------------------------------------------------------
# Skills
# ---------------------------------------------------------------------------

@router.get("/skills", response_model=List[SkillDefinition])
def list_skills() -> list[SkillDefinition]:
    return store.list_skills()


@router.post("/skills", response_model=SkillDefinition)
def create_skill(payload: SkillDefinitionCreate) -> SkillDefinition:
    return store.create_skill(payload)


# ---------------------------------------------------------------------------
# Agents
# ---------------------------------------------------------------------------

@router.get("/agents", response_model=List[AgentDefinition])
def list_agents() -> list[AgentDefinition]:
    return store.list_agents()


@router.post("/agents", response_model=AgentDefinition)
def create_agent(payload: AgentDefinitionCreate) -> AgentDefinition:
    return store.create_agent(payload)


@router.put("/agents/{agent_id}", response_model=AgentDefinition)
def update_agent(agent_id: str, payload: AgentDefinitionUpdate) -> AgentDefinition:
    updated = store.update_agent(agent_id, payload.model_dump())
    if updated is None:
        raise HTTPException(status_code=404, detail="Agent not found.")
    return updated


@router.delete("/agents/{agent_id}")
def delete_agent(agent_id: str) -> dict:
    agent = store.get_agent(agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found.")
    deleted = store.delete_agent(agent_id)
    return {"deleted": deleted}


# ---------------------------------------------------------------------------
# Workflows
# ---------------------------------------------------------------------------

@router.get("/workflows", response_model=List[WorkflowDefinition])
def list_workflows() -> list[WorkflowDefinition]:
    return store.list_workflows()


def _required_agent_count(workflow_type: str) -> int:
    for t in store.get_workflow_templates():
        if t.type == workflow_type:
            return t.required_agent_count
    return 1


@router.post("/workflows", response_model=WorkflowDefinition)
def create_workflow(payload: WorkflowDefinitionCreate) -> WorkflowDefinition:
    missing = [aid for aid in payload.specialist_agent_ids if store.get_agent(aid) is None]
    if missing:
        raise HTTPException(status_code=400, detail=f"Unknown agent IDs: {missing}")
    required = _required_agent_count(payload.type)
    if len(payload.specialist_agent_ids) < required:
        raise HTTPException(
            status_code=400,
            detail=f"{payload.type} requires at least {required} agent(s), got {len(payload.specialist_agent_ids)}.",
        )
    return store.create_workflow(payload)


@router.put("/workflows/{workflow_id}", response_model=WorkflowDefinition)
def update_workflow(workflow_id: str, payload: WorkflowDefinitionUpdate) -> WorkflowDefinition:
    missing = [aid for aid in payload.specialist_agent_ids if store.get_agent(aid) is None]
    if missing:
        raise HTTPException(status_code=400, detail=f"Unknown agent IDs: {missing}")
    updated = store.update_workflow(workflow_id, payload.model_dump())
    if updated is None:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return updated


@router.delete("/workflows/{workflow_id}")
def delete_workflow(workflow_id: str) -> dict:
    wf = store.get_workflow(workflow_id)
    if wf is None:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    store.delete_workflow(workflow_id)
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Workflow Graph (for frontend visualization)
# ---------------------------------------------------------------------------

def _resolve_agents(workflow: WorkflowDefinition) -> list[AgentDefinition]:
    return [a for aid in workflow.specialist_agent_ids if (a := store.get_agent(aid)) is not None]


@router.get("/workflows/{workflow_id}/graph", response_model=WorkflowGraph)
def get_workflow_graph(workflow_id: str) -> WorkflowGraph:
    workflow = store.get_workflow(workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    agents = _resolve_agents(workflow)

    if workflow.type == "single_agent_chat":
        from .workflows.single_agent_chat.workflow import build_single_agent_graph
        return build_single_agent_graph(workflow, agents)
    if workflow.type == "router_specialists":
        from .workflows.router_specialists.workflow import build_router_graph
        return build_router_graph(workflow, agents)
    if workflow.type == "planner_executor":
        from .workflows.planner_executor.workflow import build_planner_graph
        return build_planner_graph(workflow, agents)
    if workflow.type == "supervisor_dynamic":
        from .workflows.supervisor_dynamic.workflow import build_supervisor_graph
        return build_supervisor_graph(workflow, agents)

    raise HTTPException(status_code=400, detail=f"Unsupported workflow type: {workflow.type}")


# ---------------------------------------------------------------------------
# Run Dispatch
# ---------------------------------------------------------------------------

def _dispatch_run(
    workflow: WorkflowDefinition,
    user_input: str,
    conversation_id: Optional[str] = None,
    on_event: Optional[Callable[[TraceEvent], None]] = None,
) -> WorkflowRunResponse:
    history: list[dict] = []
    if conversation_id:
        conv = store.get_conversation(conversation_id)
        if conv:
            history = [{"role": m.role, "content": m.content} for m in conv.messages[-4:]]

    kwargs = dict(
        workflow=workflow,
        user_input=user_input,
        history=history,
        on_event=on_event,
    )

    if workflow.type == "single_agent_chat":
        from .workflows.single_agent_chat.workflow import run_single_agent_chat
        return run_single_agent_chat(store, gateway, **kwargs)
    if workflow.type == "router_specialists":
        from .workflows.router_specialists.workflow import run_router_specialists
        return run_router_specialists(store, gateway, **kwargs)
    if workflow.type == "planner_executor":
        from .workflows.planner_executor.workflow import run_planner_executor
        return run_planner_executor(store, gateway, **kwargs)
    if workflow.type == "supervisor_dynamic":
        from .workflows.supervisor_dynamic.workflow import run_supervisor_dynamic
        return run_supervisor_dynamic(store, gateway, **kwargs)

    raise HTTPException(status_code=400, detail=f"Unsupported workflow type: {workflow.type}")


# ---------------------------------------------------------------------------
# Sync Run
# ---------------------------------------------------------------------------

@router.post("/runs", response_model=WorkflowRunResponse)
def run_workflow(payload: WorkflowRunRequest) -> WorkflowRunResponse:
    workflow = store.get_workflow(payload.workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found.")

    conversation_id = payload.conversation_id
    if not conversation_id:
        conv = store.create_conversation(ConversationCreate(workflow_id=payload.workflow_id))
        conversation_id = conv.id

    result = _dispatch_run(workflow, payload.user_input, conversation_id=conversation_id)

    store.create_message(conversation_id=conversation_id, role="user", content=payload.user_input)
    store.create_message(
        conversation_id=conversation_id,
        role="assistant",
        content=result.assistant_message,
        agent_name=result.artifacts.route_agent_name,
    )
    result.conversation_id = conversation_id
    return result


# ---------------------------------------------------------------------------
# SSE Streaming Run
# ---------------------------------------------------------------------------

@router.post("/runs/stream")
def run_workflow_stream(payload: WorkflowRunRequest) -> StreamingResponse:
    workflow = store.get_workflow(payload.workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found.")

    conversation_id = payload.conversation_id
    if not conversation_id:
        conv = store.create_conversation(ConversationCreate(workflow_id=payload.workflow_id))
        conversation_id = conv.id

    stream_queue: queue.Queue = queue.Queue()

    def on_trace(event: TraceEvent) -> None:
        stream_queue.put(("trace", event.model_dump()))

    def worker() -> None:
        try:
            result = _dispatch_run(
                workflow, payload.user_input,
                conversation_id=conversation_id,
                on_event=on_trace,
            )
            store.create_message(conversation_id=conversation_id, role="user", content=payload.user_input)
            store.create_message(
                conversation_id=conversation_id,
                role="assistant",
                content=result.assistant_message,
                agent_name=result.artifacts.route_agent_name,
            )
            result.conversation_id = conversation_id
            stream_queue.put(("final", result.model_dump()))
        except Exception as exc:
            stream_queue.put(("error", {"message": str(exc)}))
        finally:
            stream_queue.put(("end", None))

    threading.Thread(target=worker, daemon=True).start()

    def event_stream():
        while True:
            event_name, body = stream_queue.get()
            if event_name == "end":
                yield "event: end\ndata: {}\n\n"
                break
            yield f"event: {event_name}\ndata: {json.dumps(body, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# Conversations
# ---------------------------------------------------------------------------

@router.get("/conversations", response_model=List[Conversation])
def list_conversations(workflow_id: Optional[str] = None) -> list[Conversation]:
    return store.list_conversations(workflow_id=workflow_id or "")


@router.post("/conversations", response_model=Conversation)
def create_conversation(payload: ConversationCreate) -> Conversation:
    wf = store.get_workflow(payload.workflow_id)
    if wf is None:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return store.create_conversation(payload)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: str) -> ConversationDetail:
    conv = store.get_conversation(conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conv


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: str) -> dict:
    deleted = store.delete_conversation(conversation_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"deleted": True}
