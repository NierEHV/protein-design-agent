from __future__ import annotations
# Router Specialists prompts

from ...schemas import AgentDefinition

ROUTER_PROMPT = """You are a workflow router. Select the best specialist agent for the user request.
Respond with EXACTLY: agent_id|reason
Available agents:
{agent_catalog}
User request: {user_input}"""


def build_router_prompt(user_input: str, agents: list[AgentDefinition]) -> str:
    catalog = "\n".join(
        f"- id={a.id}; name={a.name}; description={a.description}" for a in agents
    )
    return ROUTER_PROMPT.format(user_input=user_input, agent_catalog=catalog)


# Protein design keyword routing fallback
FALLBACK_ROUTE_KEYWORDS: dict[str, list[str]] = {
    "design_advisor": ["design", "plan", "advise", "recommend", "design", "规划", "建议"],
    "backbone_designer": ["backbone", "rfdiffusion", "scaffold", "structure", "fold", "骨架", "结构生成"],
    "sequence_designer": ["sequence", "proteinmpnn", "mpnn", "residue", "mutate", "序列", "突变"],
    "structure_validator": ["validate", "alphafold", "plddt", "rmsd", "check", "验证", "评估"],
    "screening_analyst": ["screen", "rank", "analyze", "filter", "report", "筛选", "分析", "排名"],
}


def fallback_route_keyword(user_input: str, agents: list[AgentDefinition]) -> tuple[str, str] | None:
    input_lower = user_input.lower()
    for agent_key, keywords in FALLBACK_ROUTE_KEYWORDS.items():
        if any(kw.lower() in input_lower for kw in keywords):
            for agent in agents:
                if agent_key in agent.id.lower():
                    return agent.id, f"keyword match: {keywords[:3]}"
    return None


FINALIZE_PROMPT = """You are a workflow finalizer. Compose a concise final answer for the user.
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
