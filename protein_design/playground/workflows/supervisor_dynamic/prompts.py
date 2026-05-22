from __future__ import annotations
# Supervisor Dynamic prompts

from ...schemas import AgentDefinition

ROUTER_PROMPT = """You are a workflow router. Select the best specialist for the current focus task.
Respond with EXACTLY: agent_id|reason
Available agents:
{agent_catalog}
Task: {user_input}"""


def build_router_prompt(user_input: str, agents: list[AgentDefinition]) -> str:
    catalog = "\n".join(
        f"- id={a.id}; name={a.name}; description={a.description}" for a in agents
    )
    return ROUTER_PROMPT.format(user_input=user_input, agent_catalog=catalog)


FALLBACK_ROUTE_KEYWORDS: dict[str, list[str]] = {
    "design_advisor": ["design", "plan", "advise", "规划", "建议", "方案"],
    "backbone_designer": ["backbone", "rfdiffusion", "scaffold", "骨架", "结构生成"],
    "sequence_designer": ["sequence", "proteinmpnn", "mpnn", "序列", "突变"],
    "structure_validator": ["validate", "alphafold", "plddt", "rmsd", "验证", "评估"],
    "screening_analyst": ["screen", "rank", "analyze", "report", "筛选", "分析"],
}


def fallback_route_keyword(user_input: str, agents: list[AgentDefinition]) -> tuple[str, str] | None:
    input_lower = user_input.lower()
    for agent_key, keywords in FALLBACK_ROUTE_KEYWORDS.items():
        if any(kw.lower() in input_lower for kw in keywords):
            for agent in agents:
                if agent_key in agent.id.lower():
                    return agent.id, f"keyword match: {keywords[:3]}"
    return None


SUPERVISOR_REVIEW_PROMPT = """You are a supervisor loop controller for protein design workflows.
Given the original user request and worker reports, decide whether to continue delegation.
Respond with JSON only: {"continue": true/false, "next_focus_task": "<string>", "reason": "<string>"}
Rules:
- If current output is sufficient and coherent, set continue=false.
- If key requirements are missing or quality metrics are below thresholds, set continue=true.
- Quality thresholds: pLDDT > 80, RMSD < 2.0A, TM-score > 0.5
- Current cycle: {cycle}, max cycles: {max_cycles}.

User request:
{user_input}

Recent reports:
{report_block}"""


def build_supervisor_review_prompt(
    user_input: str, reports: list[str], cycle: int, max_cycles: int
) -> str:
    recent = reports[-3:] if reports else []
    block = "\n\n".join(recent) if recent else "(no reports yet)"
    return SUPERVISOR_REVIEW_PROMPT.format(
        user_input=user_input, report_block=block, cycle=cycle, max_cycles=max_cycles
    )


SUPERVISOR_UNRESOLVED = ("todo", "unknown", "risk", "assumption", "待补充", "未知", "风险", "假设")
SUPERVISOR_COMPLETE = ("final", "complete", "done", "conclusion", "最终", "结论", "已完成")


def fallback_supervisor_review_decision(
    user_input: str, reports: list[str], cycle: int, max_cycles: int
) -> tuple[bool, str, str]:
    if cycle >= max_cycles:
        return False, "", "Reached max cycle limit."
    if not reports:
        return True, "Start with the first task.", "No reports yet."
    latest = reports[-1].lower()
    if any(t in latest for t in SUPERVISOR_UNRESOLVED):
        return True, "Refine missing details.", "Fallback: latest report has unresolved items."
    if any(t in latest for t in SUPERVISOR_COMPLETE):
        return False, "", "Fallback: latest report appears complete."
    return False, "", "Fallback: no strong signal to continue."


FINALIZE_PROMPT = """You are a workflow finalizer for protein design. Synthesize supervisor loop reports.
Keep under 8 sentences. Include key quality metrics if available.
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
    return f"[{agent_name} — Supervisor Loop Results]\n\n{answer}"
