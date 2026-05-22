from __future__ import annotations
# Single Agent Chat prompts

from ...schemas import AgentDefinition

FINALIZE_PROMPT = """You are a workflow finalizer. Compose a concise final answer for the user based on the original request and specialist response.
Keep it under 6 sentences.
User request: {user_input}
Specialist: {agent_name}
Specialist response: {specialist_answer}"""


def build_finalize_prompt(user_input: str, agent: AgentDefinition, specialist_answer: str) -> str:
    return FINALIZE_PROMPT.format(
        user_input=user_input,
        agent_name=agent.name,
        specialist_answer=specialist_answer,
    )


def build_fallback_response(agent_name: str, answer: str) -> str:
    return f"[{agent_name}]\n\n{answer}"
