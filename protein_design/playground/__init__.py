from __future__ import annotations
"""Interactive Agent Framework for Protein Design.

Mirrors the Multi-Agent-Playground architecture:
    schemas  → Pydantic data models
    store    → SQLite persistence + skill discovery
    runtime  → LLMGateway (OpenAI client, tool-calling loop)
    routes   → FastAPI REST + SSE endpoints
    workflows → LangGraph multi-agent orchestration
"""
