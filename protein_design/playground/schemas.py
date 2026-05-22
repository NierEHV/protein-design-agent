from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

WorkflowType = Literal[
    "router_specialists",
    "planner_executor",
    "supervisor_dynamic",
    "single_agent_chat",
]
BuiltinCapability = Literal["filesystem", "fs_list", "fs_read", "fs_write"]
TraceEventType = Literal[
    "run_started",
    "node_entered",
    "node_exited",
    "route_selected",
    "message_generated",
    "state_updated",
    "run_finished",
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Skill
# ---------------------------------------------------------------------------

class SkillDefinitionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=200)
    instruction: str = Field(min_length=1)


class SkillDefinition(SkillDefinitionCreate):
    id: str
    source_provider: Optional[str] = None
    source_skill_id: Optional[str] = None
    tool: Optional[Dict[str, Any]] = None
    local_path: Optional[str] = None
    runtime_preflight: Optional[Dict[str, Any]] = None


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------

class AgentDefinitionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=200)
    system_prompt: str = Field(min_length=1)
    model: Optional[str] = None
    skill_ids: List[str] = Field(default_factory=list)
    builtin_capabilities: List[BuiltinCapability] = Field(default_factory=list)


class AgentDefinition(AgentDefinitionCreate):
    id: str


class AgentDefinitionUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=200)
    system_prompt: str = Field(min_length=1)
    model: Optional[str] = None
    skill_ids: List[str] = Field(default_factory=list)
    builtin_capabilities: List[BuiltinCapability] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Workflow
# ---------------------------------------------------------------------------

class WorkflowDefinitionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    type: WorkflowType
    specialist_agent_ids: List[str] = Field(default_factory=list)
    router_prompt: str = Field(
        default="You are a workflow router. Pick the best specialist based on user intent."
    )
    finalizer_enabled: bool = True


class WorkflowDefinition(WorkflowDefinitionCreate):
    id: str


class WorkflowDefinitionUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    type: WorkflowType
    specialist_agent_ids: List[str] = Field(default_factory=list)
    router_prompt: str = Field(
        default="You are a workflow router. Pick the best specialist based on user intent."
    )
    finalizer_enabled: bool = True


class WorkflowTemplate(BaseModel):
    type: WorkflowType
    label: str
    description: str
    required_agent_count: int


class WorkflowNode(BaseModel):
    id: str
    label: str
    kind: Literal["start", "logic", "agent", "final", "end", "group"]
    parent_id: Optional[str] = None


class WorkflowEdge(BaseModel):
    source: str
    target: str
    label: Optional[str] = None


class WorkflowGraph(BaseModel):
    nodes: List[WorkflowNode]
    edges: List[WorkflowEdge]


# ---------------------------------------------------------------------------
# Trace & Run
# ---------------------------------------------------------------------------

class TraceEvent(BaseModel):
    type: TraceEventType
    title: str
    detail: str
    at: str = Field(default_factory=utc_now_iso)
    payload: Dict[str, Any] = Field(default_factory=dict)


class RunArtifacts(BaseModel):
    route_agent_id: Optional[str] = None
    route_agent_name: Optional[str] = None
    route_reason: Optional[str] = None
    specialist_answer: Optional[str] = None
    final_answer: Optional[str] = None


class WorkflowRunRequest(BaseModel):
    workflow_id: str
    user_input: str = Field(min_length=1)
    conversation_id: Optional[str] = None


class WorkflowRunResponse(BaseModel):
    workflow_id: str
    user_input: str
    assistant_message: str
    trace: List[TraceEvent]
    graph: WorkflowGraph
    artifacts: RunArtifacts
    conversation_id: Optional[str] = None


# ---------------------------------------------------------------------------
# Conversation
# ---------------------------------------------------------------------------

class ConversationCreate(BaseModel):
    workflow_id: str = Field(min_length=1)


class Conversation(BaseModel):
    id: str
    title: Optional[str] = None
    workflow_id: str = ""
    created_at: str
    updated_at: str


class Message(BaseModel):
    id: str
    conversation_id: str
    role: str
    content: str
    agent_name: Optional[str] = None
    created_at: str


class ConversationDetail(Conversation):
    messages: List[Message] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Settings / Model Profile
# ---------------------------------------------------------------------------

class ModelProfile(BaseModel):
    id: str
    provider: str = "custom"
    name: str = "Default"
    api_key: str = ""
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini"


class EnvVarEntry(BaseModel):
    key: str = Field(min_length=1)
    value: str = ""


class AppSettings(BaseModel):
    model_profiles: List[ModelProfile] = Field(default_factory=list)
    active_model_profile_id: Optional[str] = None
    env_vars: List[EnvVarEntry] = Field(default_factory=list)
    env_path: str = ""
