from __future__ import annotations
"""LLM Gateway — OpenAI-compatible client with tool-calling loop.

Mirrors Multi-Agent-Playground's LLMGateway (runtime.py):
    - Manages OpenAI client lifecycle
    - Composes system prompts from agent + skills + capabilities
    - Runs tool-calling loop (max 4 rounds)
    - Dispatches skill execution (filesystem builtins + protein design tools)
    - Provides fallback when no API key configured
"""

import json
import os
import traceback
from pathlib import Path
from typing import Any, Callable, Optional

from .schemas import AgentDefinition, TraceEvent
from .settings_bridge import AppSettingsBridge, ModelProfile
from .adapters.skill_adapter import (
    build_skill_registry,
    get_openai_tools,
    get_skill_instruction_block,
)

WORKSPACE = Path(__file__).parent.parent.parent / "design_output"


class LLMGateway:
    """Central gateway for LLM interactions with tool calling."""

    def __init__(self, settings_bridge: Optional[AppSettingsBridge] = None):
        self.settings = settings_bridge or AppSettingsBridge()
        self.client: Any = None
        self.api_configured: bool = False
        self._skill_registry: dict[str, dict] | None = None

    # ------------------------------------------------------------------
    # Client lifecycle
    # ------------------------------------------------------------------

    def refresh_client(self) -> None:
        """Re-initialize OpenAI client from active profile."""
        try:
            from openai import OpenAI
        except ImportError:
            self.client = None
            self.api_configured = False
            return

        profile = self.settings.get_active_profile()
        if profile.is_complete():
            self.client = OpenAI(
                api_key=profile.api_key,
                base_url=profile.base_url,
            )
            self.api_configured = True
        else:
            self.client = None
            self.api_configured = False

    def get_active_model(self) -> str:
        """Get the active model name."""
        profile = self.settings.get_active_profile()
        return profile.model if profile.model else "gpt-4o-mini"

    # ------------------------------------------------------------------
    # Skill registry
    # ------------------------------------------------------------------

    @property
    def skill_registry(self) -> dict[str, dict]:
        if self._skill_registry is None:
            self._skill_registry = build_skill_registry()
        return self._skill_registry

    def get_tools_for_skills(self, skill_ids: list[str]) -> list[dict]:
        """Get OpenAI function-calling tool schemas for given skill IDs."""
        all_tools = get_openai_tools(self.skill_registry)
        if not skill_ids:
            return all_tools
        return [t for t in all_tools if t["function"]["name"] in skill_ids]

    # ------------------------------------------------------------------
    # System prompt composition
    # ------------------------------------------------------------------

    def compose_system_prompt(
        self,
        agent: AgentDefinition,
        skill_ids: list[str] | None = None,
    ) -> str:
        """Build the full system prompt: agent prompt + skills + capabilities."""
        parts = [agent.system_prompt]

        # Add available skills
        skill_ids = skill_ids or agent.skill_ids
        if skill_ids or agent.builtin_capabilities:
            relevant = {}
            for sid in skill_ids:
                if sid in self.skill_registry:
                    relevant[sid] = self.skill_registry[sid]
            # Always include filesystem builtins if requested
            for cap in agent.builtin_capabilities:
                fs_id = f"fs_{cap}" if not cap.startswith("fs_") else cap
                if fs_id in self.skill_registry:
                    relevant[fs_id] = self.skill_registry[fs_id]
            if relevant:
                parts.append(get_skill_instruction_block(relevant))

        # Add builtin capabilities description
        if "filesystem" in agent.builtin_capabilities or any(
            c in agent.builtin_capabilities for c in ("fs_list", "fs_read", "fs_write")
        ):
            parts.append(
                "You have filesystem access. Use fs_list to explore directories, "
                "fs_read to read files, and fs_write to save results. "
                "The workspace is at: " + str(WORKSPACE)
            )

        return "\n\n".join(parts)

    # ------------------------------------------------------------------
    # Agent execution (tool calling loop)
    # ------------------------------------------------------------------

    def run_agent(
        self,
        agent: AgentDefinition,
        user_input: str,
        history: list[dict] | None = None,
        on_trace: Callable[[TraceEvent], None] | None = None,
        max_rounds: int = 4,
    ) -> dict:
        """Execute an agent with tool-calling loop.

        Returns {"content": str, "tool_calls": list, "trace": list}
        """
        trace: list[TraceEvent] = []
        tools = self.get_tools_for_skills(agent.skill_ids)
        system_prompt = self.compose_system_prompt(agent)

        messages: list[dict] = [
            {"role": "system", "content": system_prompt},
        ]
        if history:
            messages.extend(history)
        messages.append({"role": "user", "content": user_input})

        if not self.api_configured or not self.client:
            return self._fallback_response(user_input, agent, tools)

        for round_num in range(max_rounds):
            try:
                response = self.client.chat.completions.create(
                    model=self.get_active_model(),
                    messages=messages,
                    tools=tools if tools else None,
                    tool_choice="auto" if tools else None,
                )
            except Exception as exc:
                if on_trace:
                    on_trace(TraceEvent(
                        type="state_updated",
                        title="LLM Error",
                        detail=str(exc),
                    ))
                return {"content": f"LLM call failed: {exc}", "tool_calls": [], "trace": trace}

            msg = response.choices[0].message

            if msg.content:
                if on_trace:
                    on_trace(TraceEvent(
                        type="message_generated",
                        title=f"{agent.name} Response",
                        detail=msg.content[:200],
                    ))

            # If no tool calls, return content
            if not msg.tool_calls:
                return {
                    "content": msg.content or "",
                    "tool_calls": [],
                    "trace": [t.model_dump() for t in trace],
                }

            # Process tool calls
            messages.append({
                "role": "assistant",
                "content": msg.content,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                    }
                    for tc in msg.tool_calls
                ],
            })

            for tc in msg.tool_calls:
                tool_name = tc.function.name
                try:
                    tool_args = json.loads(tc.function.arguments)
                except json.JSONDecodeError:
                    tool_args = {}

                if on_trace:
                    on_trace(TraceEvent(
                        type="state_updated",
                        title=f"Tool: {tool_name}",
                        detail=f"Args: {json.dumps(tool_args, default=str)[:200]}",
                        payload={"tool_name": tool_name, "args": tool_args},
                    ))

                tool_result = self._execute_tool(tool_name, tool_args)

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(tool_result, default=str),
                })

        # Final round: force response without tools
        try:
            final = self.client.chat.completions.create(
                model=self.get_active_model(),
                messages=messages,
            )
            return {
                "content": final.choices[0].message.content or "",
                "tool_calls": [t.model_dump() for t in trace],
                "trace": [t.model_dump() for t in trace],
            }
        except Exception:
            return {
                "content": "Completed tool execution. See trace for details.",
                "tool_calls": [],
                "trace": [t.model_dump() for t in trace],
            }

    # ------------------------------------------------------------------
    # Tool execution dispatch
    # ------------------------------------------------------------------

    def _execute_tool(self, tool_name: str, args: dict) -> dict:
        """Dispatch tool execution. Filesystem tools handled in-process,
        protein design tools delegated to skill_executor subprocess."""
        if tool_name.startswith("fs_"):
            return self._execute_filesystem(tool_name, args)
        return self._execute_skill(tool_name, args)

    def _execute_filesystem(self, tool_name: str, args: dict) -> dict:
        """Builtin filesystem operations."""
        path = Path(args.get("path", "."))
        if not path.is_absolute():
            path = WORKSPACE / path

        if tool_name == "fs_read":
            if not path.exists():
                return {"error": f"File not found: {path}"}
            offset = args.get("offset", 0)
            limit = args.get("limit")
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            if limit:
                lines = lines[offset:offset + limit]
            else:
                lines = lines[offset:]
            return {"content": "\n".join(lines), "lines": len(lines), "path": str(path)}

        elif tool_name == "fs_write":
            content = args.get("content", "")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            return {"written": len(content), "path": str(path)}

        elif tool_name == "fs_list":
            recursive = args.get("recursive", False)
            if not path.exists():
                return {"error": f"Directory not found: {path}"}
            if recursive:
                entries = []
                for p in sorted(path.rglob("*")):
                    entries.append({"name": str(p.relative_to(path)), "type": "dir" if p.is_dir() else "file"})
            else:
                entries = []
                for p in sorted(path.iterdir()):
                    entries.append({"name": p.name, "type": "dir" if p.is_dir() else "file"})
            return {"entries": entries, "path": str(path), "count": len(entries)}

        return {"error": f"Unknown filesystem tool: {tool_name}"}

    def _execute_skill(self, tool_name: str, args: dict) -> dict:
        """Execute a protein design skill via subprocess."""
        import subprocess

        skill = self.skill_registry.get(tool_name)
        if not skill:
            return {"error": f"Unknown skill: {tool_name}"}

        tool = skill.get("tool", {})
        cmd_parts = tool.get("command", "").split()
        if not cmd_parts:
            return {"error": f"No command for skill: {tool_name}"}

        try:
            result = subprocess.run(
                cmd_parts,
                input=json.dumps(args),
                capture_output=True,
                text=True,
                timeout=tool.get("timeout_seconds", 3600),
                cwd=str(WORKSPACE),
            )
            if result.returncode != 0:
                return {"error": result.stderr[:1000] or f"Exit code {result.returncode}"}
            try:
                return json.loads(result.stdout)
            except json.JSONDecodeError:
                return {"content": result.stdout[:5000]}
        except subprocess.TimeoutExpired:
            return {"error": f"Skill {tool_name} timed out"}
        except FileNotFoundError:
            return {"error": f"Command not found: {cmd_parts[0]}"}

    # ------------------------------------------------------------------
    # Simple LLM call (no tools)
    # ------------------------------------------------------------------

    def call_llm(self, prompt: str, temperature: float = 0) -> str:
        """Simple LLM call without tool-calling. Used by workflow routing/finalization."""
        if not self.api_configured or not self.client:
            return prompt[:200]
        try:
            response = self.client.chat.completions.create(
                model=self.get_active_model(),
                messages=[{"role": "user", "content": prompt}],
                temperature=temperature,
            )
            return response.choices[0].message.content or ""
        except Exception:
            return prompt[:200]

    # ------------------------------------------------------------------
    # Routing
    # ------------------------------------------------------------------

    def route(self, user_input: str, agents: list[AgentDefinition]) -> tuple[str, str]:
        """Route user input to the best specialist agent. Returns (agent_id, reason)."""
        if not agents:
            return ("", "no agents available")

        if self.api_configured and self.client:
            agent_list = "\n".join(
                f"- {a.id}: {a.name} — {a.description}" for a in agents
            )
            try:
                response = self.client.chat.completions.create(
                    model=self.get_active_model(),
                    messages=[{
                        "role": "system",
                        "content": (
                            "You are a workflow router. Given a user request and a list of "
                            "specialist agents, pick the single best agent to handle it.\n"
                            "Respond with ONLY: agent_id|reason\n\n"
                            f"Agents:\n{agent_list}"
                        ),
                    }, {
                        "role": "user",
                        "content": user_input,
                    }],
                )
                content = response.choices[0].message.content or ""
                if "|" in content:
                    agent_id, reason = content.split("|", 1)
                    return (agent_id.strip(), reason.strip())
            except Exception:
                pass

        # Keyword fallback
        lower = user_input.lower()
        for agent in agents:
            keywords = agent.description.lower().split()
            if any(kw in lower for kw in keywords[:3]):
                return (agent.id, f"keyword match: {keywords[:3]}")
        return (agents[0].id if agents else "", "default (first agent)")

    # ------------------------------------------------------------------
    # Fallback (no API key)
    # ------------------------------------------------------------------

    def _fallback_response(
        self,
        user_input: str,
        agent: AgentDefinition,
        tools: list[dict],
    ) -> dict:
        """Generate a response when no LLM API is configured."""
        tool_names = [t["function"]["name"] for t in tools]

        return {
            "content": (
                f"[{agent.name} — Offline Mode]\n\n"
                f"I received your request but no LLM API key is configured. "
                f"Please configure a model profile in Settings to enable AI-powered responses.\n\n"
                f"Your input: \"{user_input[:200]}\"\n\n"
                f"Available tools: {', '.join(tool_names[:10])}\n\n"
                f"Tip: Set OPENAI_API_KEY environment variable or add a profile in Settings."
            ),
            "tool_calls": [],
            "trace": [],
        }
