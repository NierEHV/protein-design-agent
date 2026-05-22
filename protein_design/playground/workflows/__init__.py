from __future__ import annotations
"""LangGraph workflow templates for protein design multi-agent orchestration."""

from typing import Any, Callable

from ..schemas import TraceEvent

# Workflow modules are imported lazily by callers (they require langgraph)
__all__ = [
    "single_agent_chat",
    "planner_executor",
    "router_specialists",
    "supervisor_dynamic",
    "make_tool_trace_hook",
    "workflow_graph_from_compiled",
]

from .langgraph_adapter import workflow_graph_from_compiled


def make_tool_trace_hook(
    agent_name: str,
    agent_id: str,
    push: Callable[[list[TraceEvent], TraceEvent], None],
    trace: list[TraceEvent],
) -> Callable[[dict[str, Any]], None]:
    """Shared tool trace hook factory used by all workflow types.

    Converts tool execution metadata into TraceEvents pushed to the trace list.
    """

    def on_tool_trace(meta: dict[str, Any]) -> None:
        stage = str(meta.get("stage") or "")
        tool_name = str(meta.get("tool_name") or "tool")

        if stage == "tool_started":
            push(
                trace,
                TraceEvent(
                    type="state_updated",
                    title="Tool Started",
                    detail=f"{agent_name} is running {tool_name}.",
                    payload={
                        "node_id": agent_id,
                        "agent_id": agent_id,
                        "tool_name": tool_name,
                        "tool_call_id": meta.get("tool_call_id"),
                        "input_keys": meta.get("input_keys", []),
                        "skill_id": meta.get("skill_id"),
                        "skill_name": meta.get("skill_name"),
                    },
                ),
            )
            return

        if stage == "tool_retry":
            attempt = int(meta.get("attempt") or 1)
            max_attempts = int(meta.get("max_attempts") or attempt)
            reason = str(meta.get("reason") or "Transient failure, retrying.")
            push(
                trace,
                TraceEvent(
                    type="state_updated",
                    title="Tool Retry",
                    detail=f"{tool_name} attempt {attempt}/{max_attempts} failed: {reason[:120]}",
                    payload={
                        "node_id": agent_id,
                        "agent_id": agent_id,
                        "tool_name": tool_name,
                        "tool_call_id": meta.get("tool_call_id"),
                        "attempt": attempt,
                        "max_attempts": max_attempts,
                        "delay_ms": meta.get("delay_ms"),
                        "skill_id": meta.get("skill_id"),
                        "skill_name": meta.get("skill_name"),
                    },
                ),
            )
            return

        if stage == "tool_blocked":
            reason = str(meta.get("reason") or "Tool execution failed; continuing without this tool.")
            push(
                trace,
                TraceEvent(
                    type="state_updated",
                    title="Tool Unavailable",
                    detail=reason[:220],
                    payload={
                        "node_id": agent_id,
                        "agent_id": agent_id,
                        "tool_name": tool_name,
                        "tool_call_id": meta.get("tool_call_id"),
                        "skill_id": meta.get("skill_id"),
                        "skill_name": meta.get("skill_name"),
                        "missing_env_vars": meta.get("missing_env_vars", []),
                        "missing_shell_dependencies": meta.get("missing_shell_dependencies", []),
                        "missing_launchers": meta.get("missing_launchers", []),
                    },
                ),
            )
            return

        if stage != "tool_finished":
            return

        ok = bool(meta.get("ok"))
        generated_files = meta.get("generated_files")
        files = generated_files if isinstance(generated_files, list) else []
        detail = f"{agent_name} finished {tool_name} ({'success' if ok else 'failed'})."
        attempt_count = int(meta.get("attempt_count") or 1)
        max_attempts = int(meta.get("max_attempts") or 1)
        if max_attempts > 1:
            detail += f" Attempts {attempt_count}/{max_attempts}."
        if ok and files:
            detail += f" Generated {len(files)} file(s)."
        if (not ok) and meta.get("error"):
            detail += f" Error: {str(meta.get('error'))[:140]}"
        push(
            trace,
            TraceEvent(
                type="state_updated",
                title="Tool Finished" if ok else "Tool Failed",
                detail=detail,
                payload={
                    "node_id": agent_id,
                    "agent_id": agent_id,
                    "tool_name": tool_name,
                    "tool_call_id": meta.get("tool_call_id"),
                    "ok": ok,
                    "duration_ms": meta.get("duration_ms"),
                    "attempt_count": attempt_count,
                    "max_attempts": max_attempts,
                    "output_dir": meta.get("output_dir"),
                    "generated_files": files,
                },
            ),
        )

        result_preview = str(meta.get("result_preview") or "").strip()
        if result_preview:
            push(
                trace,
                TraceEvent(
                    type="message_generated",
                    title="Tool Output",
                    detail=f"{tool_name} produced output.",
                    payload={
                        "node_id": agent_id,
                        "agent_id": agent_id,
                        "tool_name": tool_name,
                        "preview": result_preview[:180],
                    },
                ),
            )

    return on_tool_trace
