from __future__ import annotations
# Planner Executor prompts

from ...schemas import AgentDefinition

PLAN_TASKS_PROMPT = """You are a planning module for protein design workflows.
Decompose the user request into at most {max_tasks} executable tasks.
{multi_hint}
{agent_catalog}
Return ONLY a JSON array of strings.
User request: {user_input}"""


def build_plan_tasks_prompt(
    user_input: str,
    max_tasks: int = 4,
    force_multi: bool = False,
    agents: list[AgentDefinition] | None = None,
) -> str:
    multi_hint = (
        "Prefer at least 2 tasks when the request includes multiple intents."
        if force_multi
        else "Use the minimum number of tasks needed."
    )
    agent_catalog = ""
    if agents:
        catalog_lines = "\n".join(
            f"- name={a.name}; description={a.description}" for a in agents
        )
        agent_catalog = (
            "Available specialists:\n"
            f"{catalog_lines}\n"
            "Plan tasks so they map clearly onto available specialists. "
            "For protein design: separate backbone generation, sequence design, "
            "validation, and screening into distinct tasks.\n"
        )
    return PLAN_TASKS_PROMPT.format(
        user_input=user_input,
        max_tasks=max_tasks,
        multi_hint=multi_hint,
        agent_catalog=agent_catalog,
    )


def should_force_multi(user_input: str) -> bool:
    multi_hints = (" and ", " also ", " then ", "同时", "另外", "并且", "然后", "接着", "最后")
    return any(h in user_input for h in multi_hints)


def fallback_plan_tasks(user_input: str, max_tasks: int = 4) -> list[str]:
    separators = ["。", ";", "\n", "，"]
    tasks = [user_input]
    for sep in separators:
        new_tasks = []
        for t in tasks:
            new_tasks.extend(t.split(sep))
        if len(new_tasks) > len(tasks):
            tasks = new_tasks
            break
    return [t.strip() for t in tasks if t.strip()][:max_tasks]


ROUTER_PROMPT = """You are a workflow router. Select the best specialist for the task.
Respond with EXACTLY: agent_id|reason
Available agents:
{agent_catalog}
Task: {user_input}"""


def build_router_prompt(user_input: str, agents: list[AgentDefinition]) -> str:
    catalog = "\n".join(
        f"- id={a.id}; name={a.name}; description={a.description}" for a in agents
    )
    return ROUTER_PROMPT.format(user_input=user_input, agent_catalog=catalog)


# Protein design routing fallback
FALLBACK_TASK_KEYWORDS: dict[str, list[str]] = {
    "backbone": ["backbone", "rfdiffusion", "scaffold", "fold", "骨架", "结构生成"],
    "sequence": ["sequence", "proteinmpnn", "mpnn", "residue", "序列", "氨基酸"],
    "validation": ["validate", "alphafold", "plddt", "rmsd", "验证", "评估", "quality"],
    "analysis": ["screen", "rank", "analyze", "report", "筛选", "分析", "报告"],
}


def fallback_route_keyword(user_input: str, agents: list[AgentDefinition]) -> tuple[str, str] | None:
    input_lower = user_input.lower()
    for tag, keywords in FALLBACK_TASK_KEYWORDS.items():
        if any(kw.lower() in input_lower for kw in keywords):
            for agent in agents:
                if tag in agent.id.lower() or tag in agent.name.lower():
                    return agent.id, f"keyword match: {keywords[:3]}"
    return None


FINALIZE_PROMPT = """You are a workflow finalizer for protein design. Synthesize the task reports into a final answer.
Keep it under 8 sentences. Include key metrics (pLDDT, RMSD, TM-score) if available.
User request: {user_input}
Specialist: {agent_name}
Reports: {specialist_answer}"""


def build_finalize_prompt(user_input: str, agent: AgentDefinition, specialist_answer: str) -> str:
    return FINALIZE_PROMPT.format(
        user_input=user_input,
        agent_name=agent.name,
        specialist_answer=specialist_answer,
    )


def build_fallback_response(agent_name: str, answer: str) -> str:
    return f"[{agent_name} — Task Reports]\n\n{answer}"
