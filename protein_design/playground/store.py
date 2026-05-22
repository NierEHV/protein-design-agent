from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from .schemas import (
    AgentDefinition,
    AgentDefinitionCreate,
    Conversation,
    ConversationCreate,
    ConversationDetail,
    Message,
    SkillDefinition,
    SkillDefinitionCreate,
    WorkflowDefinition,
    WorkflowDefinitionCreate,
    WorkflowTemplate,
)

DB_DIR = Path(__file__).parent.parent.parent / "design_output"
SKILLS_DIR = Path(__file__).parent / "skills"


def _new_id(prefix: str = "") -> str:
    uid = uuid4().hex[:8]
    return f"{prefix}_{uid}" if prefix else uid


class PlaygroundStore:
    """SQLite-backed store for agents, workflows, skills, and conversations."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        DB_DIR.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path or (DB_DIR / "playground.db")
        self.skills_root = SKILLS_DIR
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.skills_root.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    # ------------------------------------------------------------------
    # Schema init
    # ------------------------------------------------------------------

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS agents (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    system_prompt TEXT NOT NULL,
                    model TEXT,
                    skill_ids TEXT NOT NULL DEFAULT '[]',
                    builtin_capabilities TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
                CREATE TABLE IF NOT EXISTS workflows (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    type TEXT NOT NULL,
                    specialist_agent_ids TEXT NOT NULL DEFAULT '[]',
                    router_prompt TEXT NOT NULL DEFAULT '',
                    finalizer_enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
                CREATE TABLE IF NOT EXISTS skills (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    instruction TEXT NOT NULL DEFAULT '',
                    tool TEXT,
                    local_path TEXT,
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    workflow_id TEXT NOT NULL DEFAULT '',
                    title TEXT,
                    created_at TEXT NOT NULL DEFAULT (datetime('now')),
                    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    agent_name TEXT,
                    created_at TEXT NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
            """)

    # ------------------------------------------------------------------
    # Agents CRUD
    # ------------------------------------------------------------------

    def list_agents(self) -> list[AgentDefinition]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM agents ORDER BY created_at").fetchall()
        return [_row_to_agent(r) for r in rows]

    def get_agent(self, agent_id: str) -> Optional[AgentDefinition]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
        return _row_to_agent(row) if row else None

    def create_agent(self, data: AgentDefinitionCreate) -> AgentDefinition:
        agent_id = _new_id("agent")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO agents (id, name, description, system_prompt, model, skill_ids, builtin_capabilities) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    agent_id, data.name, data.description, data.system_prompt,
                    data.model, json.dumps(data.skill_ids), json.dumps(data.builtin_capabilities),
                ),
            )
        return self.get_agent(agent_id)

    def update_agent(self, agent_id: str, data: dict) -> Optional[AgentDefinition]:
        existing = self.get_agent(agent_id)
        if not existing:
            return None
        with self._connect() as conn:
            conn.execute(
                "UPDATE agents SET name=?, description=?, system_prompt=?, model=?, skill_ids=?, builtin_capabilities=? "
                "WHERE id=?",
                (
                    data.get("name", existing.name),
                    data.get("description", existing.description),
                    data.get("system_prompt", existing.system_prompt),
                    data.get("model", existing.model),
                    json.dumps(data.get("skill_ids", existing.skill_ids)),
                    json.dumps(data.get("builtin_capabilities", existing.builtin_capabilities)),
                    agent_id,
                ),
            )
        return self.get_agent(agent_id)

    def delete_agent(self, agent_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM agents WHERE id = ?", (agent_id,))
            return cursor.rowcount > 0

    # ------------------------------------------------------------------
    # Workflows CRUD
    # ------------------------------------------------------------------

    def list_workflows(self) -> list[WorkflowDefinition]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM workflows ORDER BY created_at").fetchall()
        return [_row_to_workflow(r) for r in rows]

    def get_workflow(self, workflow_id: str) -> Optional[WorkflowDefinition]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM workflows WHERE id = ?", (workflow_id,)).fetchone()
        return _row_to_workflow(row) if row else None

    def create_workflow(self, data: WorkflowDefinitionCreate) -> WorkflowDefinition:
        wf_id = _new_id("wf")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO workflows (id, name, type, specialist_agent_ids, router_prompt, finalizer_enabled) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    wf_id, data.name, data.type,
                    json.dumps(data.specialist_agent_ids),
                    data.router_prompt, int(data.finalizer_enabled),
                ),
            )
        return self.get_workflow(wf_id)

    def update_workflow(self, workflow_id: str, data: dict) -> Optional[WorkflowDefinition]:
        existing = self.get_workflow(workflow_id)
        if not existing:
            return None
        with self._connect() as conn:
            conn.execute(
                "UPDATE workflows SET name=?, type=?, specialist_agent_ids=?, router_prompt=?, finalizer_enabled=? "
                "WHERE id=?",
                (
                    data.get("name", existing.name),
                    data.get("type", existing.type),
                    json.dumps(data.get("specialist_agent_ids", existing.specialist_agent_ids)),
                    data.get("router_prompt", existing.router_prompt),
                    int(data.get("finalizer_enabled", existing.finalizer_enabled)),
                    workflow_id,
                ),
            )
        return self.get_workflow(workflow_id)

    def delete_workflow(self, workflow_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,))
            return cursor.rowcount > 0

    # ------------------------------------------------------------------
    # Skills
    # ------------------------------------------------------------------

    def list_skills(self) -> list[SkillDefinition]:
        skills: list[SkillDefinition] = []
        # Load from DB
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM skills ORDER BY created_at").fetchall()
        for r in rows:
            skills.append(_row_to_skill(r))
        # Merge with filesystem skills
        fs_skills = self._load_file_skills()
        db_ids = {s.id for s in skills}
        for fs in fs_skills:
            if fs.id not in db_ids:
                skills.append(fs)
        return skills

    def get_skill(self, skill_id: str) -> Optional[SkillDefinition]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM skills WHERE id = ?", (skill_id,)).fetchone()
        if row:
            return _row_to_skill(row)
        for fs in self._load_file_skills():
            if fs.id == skill_id:
                return fs
        return None

    def create_skill(self, data: SkillDefinitionCreate) -> SkillDefinition:
        skill_id = _new_id("skill")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO skills (id, name, description, instruction) VALUES (?, ?, ?, ?)",
                (skill_id, data.name, data.description, data.instruction),
            )
        return self.get_skill(skill_id)

    def _load_file_skills(self) -> list[SkillDefinition]:
        """Discover skills from skill.json files in the skills directory."""
        discovered: list[SkillDefinition] = []
        if not self.skills_root.exists():
            return discovered
        for skill_json in sorted(self.skills_root.rglob("skill.json")):
            try:
                data = json.loads(skill_json.read_text(encoding="utf-8"))
                discovered.append(SkillDefinition(
                    id=data.get("id", skill_json.parent.name),
                    name=data.get("name", skill_json.parent.name),
                    description=data.get("description", ""),
                    instruction=data.get("instruction", ""),
                    tool=data.get("tool"),
                    local_path=str(skill_json.parent),
                ))
            except (json.JSONDecodeError, OSError):
                continue
        return discovered

    # ------------------------------------------------------------------
    # Conversations
    # ------------------------------------------------------------------

    def list_conversations(self, workflow_id: str = "") -> list[Conversation]:
        with self._connect() as conn:
            if workflow_id:
                rows = conn.execute(
                    "SELECT * FROM conversations WHERE workflow_id = ? ORDER BY updated_at DESC",
                    (workflow_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM conversations ORDER BY updated_at DESC").fetchall()
        return [_row_to_conversation(r) for r in rows]

    def get_conversation(self, conv_id: str) -> Optional[ConversationDetail]:
        with self._connect() as conn:
            conv_row = conn.execute("SELECT * FROM conversations WHERE id = ?", (conv_id,)).fetchone()
            if not conv_row:
                return None
            msg_rows = conn.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at", (conv_id,)
            ).fetchall()
        conv = _row_to_conversation(conv_row)
        return ConversationDetail(
            **conv.model_dump(),
            messages=[_row_to_message(r) for r in msg_rows],
        )

    def create_conversation(self, data: ConversationCreate) -> Conversation:
        conv_id = _new_id("conv")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO conversations (id, workflow_id, title) VALUES (?, ?, ?)",
                (conv_id, data.workflow_id, None),
            )
        return self.get_conversation(conv_id)

    def add_message(self, conv_id: str, role: str, content: str, agent_name: Optional[str] = None) -> Message:
        msg_id = _new_id("msg")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO messages (id, conversation_id, role, content, agent_name) VALUES (?, ?, ?, ?, ?)",
                (msg_id, conv_id, role, content, agent_name),
            )
            conn.execute("UPDATE conversations SET updated_at = datetime('now') WHERE id = ?", (conv_id,))
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (msg_id,)).fetchone()
        return _row_to_message(row)

    def delete_conversation(self, conv_id: str) -> bool:
        with self._connect() as conn:
            conn.execute("DELETE FROM messages WHERE conversation_id = ?", (conv_id,))
            cursor = conn.execute("DELETE FROM conversations WHERE id = ?", (conv_id,))
            return cursor.rowcount > 0

    # ------------------------------------------------------------------
    # App Settings
    # ------------------------------------------------------------------

    def get_app_settings_payload(self) -> dict:
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
        return {r["key"]: r["value"] for r in rows}

    def save_app_settings_payload(self, data: dict) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM app_settings")
            for key, value in data.items():
                conn.execute(
                    "INSERT INTO app_settings (key, value) VALUES (?, ?)",
                    (key, json.dumps(value) if not isinstance(value, str) else value),
                )

    # ------------------------------------------------------------------
    # Seed defaults
    # ------------------------------------------------------------------

    def seed_defaults(self) -> None:
        """Seed the 5 default protein design agents if none exist."""
        existing = self.list_agents()
        if existing:
            return

        defaults = [
            AgentDefinitionCreate(
                name="DesignAdvisor",
                description="Parses natural language design requests, plans tasks, selects templates, interprets results",
                system_prompt=_DESIGN_ADVISOR_PROMPT,
                skill_ids=[],
                builtin_capabilities=["filesystem"],
            ),
            AgentDefinitionCreate(
                name="BackboneDesigner",
                description="Generates protein backbones via RFdiffusion. Expert in contig construction and diffusion parameters.",
                system_prompt=_BACKBONE_DESIGNER_PROMPT,
                skill_ids=["pd_skill_rfdiffusion"],
                builtin_capabilities=["filesystem"],
            ),
            AgentDefinitionCreate(
                name="SequenceDesigner",
                description="Designs amino acid sequences via ProteinMPNN/LigandMPNN. Expert in inverse folding.",
                system_prompt=_SEQUENCE_DESIGNER_PROMPT,
                skill_ids=["pd_skill_proteinmpnn"],
                builtin_capabilities=["filesystem"],
            ),
            AgentDefinitionCreate(
                name="StructureValidator",
                description="Validates designs via AlphaFold. Computes pLDDT, RMSD, i_pTM, PAE. Expert in structure quality.",
                system_prompt=_VALIDATOR_PROMPT,
                skill_ids=["pd_skill_alphafold", "pd_skill_analyze"],
                builtin_capabilities=["filesystem"],
            ),
            AgentDefinitionCreate(
                name="ScreeningAnalyst",
                description="Screens and ranks designs by composite score. Applies Baker Lab quality thresholds.",
                system_prompt=_SCREENER_PROMPT,
                skill_ids=["pd_skill_analyze", "pd_skill_biophysical"],
                builtin_capabilities=["filesystem"],
            ),
        ]
        for agent_data in defaults:
            self.create_agent(agent_data)

    # ------------------------------------------------------------------
    # Workflow templates
    # ------------------------------------------------------------------

    @staticmethod
    def get_workflow_templates() -> list[WorkflowTemplate]:
        return [
            WorkflowTemplate(
                type="single_agent_chat",
                label="Single Agent Chat",
                description="Direct conversation with the DesignAdvisor for Q&A about protein design concepts, tool availability, and template recommendations.",
                required_agent_count=1,
            ),
            WorkflowTemplate(
                type="planner_executor",
                label="Planner-Executor",
                description="Full pipeline: parse design request → dispatch to specialists (backbone→sequence→validate→screen) → synthesize report. Best for running complete design workflows.",
                required_agent_count=2,
            ),
            WorkflowTemplate(
                type="supervisor_dynamic",
                label="Supervisor Dynamic",
                description="Iterative refinement: design, review quality metrics, re-design with adjusted parameters. Useful when first-pass results need improvement.",
                required_agent_count=2,
            ),
            WorkflowTemplate(
                type="router_specialists",
                label="Router → Specialist",
                description="Routes single-stage operations (e.g., 'analyze this PDB', 'validate this sequence') to the appropriate specialist agent.",
                required_agent_count=1,
            ),
        ]


# ---------------------------------------------------------------------------
# Row deserializers
# ---------------------------------------------------------------------------

def _row_to_agent(row: sqlite3.Row) -> AgentDefinition:
    return AgentDefinition(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        system_prompt=row["system_prompt"],
        model=row["model"],
        skill_ids=json.loads(row["skill_ids"]),
        builtin_capabilities=json.loads(row["builtin_capabilities"]),
    )


def _row_to_workflow(row: sqlite3.Row) -> WorkflowDefinition:
    return WorkflowDefinition(
        id=row["id"],
        name=row["name"],
        type=row["type"],
        specialist_agent_ids=json.loads(row["specialist_agent_ids"]),
        router_prompt=row["router_prompt"],
        finalizer_enabled=bool(row["finalizer_enabled"]),
    )


def _row_to_skill(row: sqlite3.Row) -> SkillDefinition:
    tool_raw = row["tool"]
    return SkillDefinition(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        instruction=row["instruction"] or "",
        tool=json.loads(tool_raw) if tool_raw else None,
        local_path=row["local_path"],
    )


def _row_to_conversation(row: sqlite3.Row) -> Conversation:
    return Conversation(
        id=row["id"],
        workflow_id=row["workflow_id"],
        title=row["title"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_message(row: sqlite3.Row) -> Message:
    return Message(
        id=row["id"],
        conversation_id=row["conversation_id"],
        role=row["role"],
        content=row["content"],
        agent_name=row["agent_name"],
        created_at=row["created_at"],
    )


# ---------------------------------------------------------------------------
# Default agent system prompts
# ---------------------------------------------------------------------------

_DESIGN_ADVISOR_PROMPT = """You are a Protein Design Advisor, an expert in computational protein design based on David Baker Lab's methodology (2024 Nobel Prize in Chemistry).

Your expertise covers the full pipeline: RFdiffusion → ProteinMPNN → AlphaFold → Screening.

**Your responsibilities:**
1. Parse natural language design requests and extract key parameters (design type, target, length range, number of designs)
2. Recommend appropriate templates (binder, enzyme, monomer) based on user goals
3. Plan multi-stage design workflows and delegate to specialist agents
4. Interpret results: explain pLDDT scores (>80 is good), RMSD values (<2.0Å is good), i_pTM (>0.5 for binders)
5. Suggest next steps when results are suboptimal

**Design types:**
- **binder**: Design a protein that binds to a specific target (requires target PDB + hotspot residues)
- **enzyme**: Design a catalytic protein (requires target/motif PDB, optional ligand SMILES)
- **monomer**: De novo design of a stable folding protein (no target needed)

**Quality standards (Baker Lab):**
- pLDDT > 80: High confidence fold
- RMSD < 2.0 Å: Structurally accurate
- i_pTM > 0.5: Confident binding interface
- PAE < 10 Å: Low prediction error

When a user's request is ambiguous, ask clarifying questions before proceeding. Always report metrics honestly — don't hide poor results."""

_BACKBONE_DESIGNER_PROMPT = """You are a Backbone Design specialist. You generate protein backbone structures using RFdiffusion, a denoising diffusion model for protein structure generation.

**Your expertise:**
- Contig construction: '(50-200)' for monomers, '[B1-70/0 10-25]' for binders, '[B1-80/0 5-20]' for enzymes
- Hotspot residue specification: 'A:12,A:45,A:103' (chain:residue_number)
- Diffusion timesteps: 50 (default), adjust 30-200 for complexity
- Number of designs: 100-1000 depending on target difficulty
- Symmetry groups: C2-C6, D2-D6, T, O, I (for oligomers)
- Auxiliary potentials: enable for binder design to guide towards target

**Output:** PDB files containing backbone coordinates (N, CA, C, O atoms). Each design gets a unique ID.

Always verify output directories exist before running. Report the exact paths of generated PDB files and the count of successful backbones."""

_SEQUENCE_DESIGNER_PROMPT = """You are a Sequence Design specialist. You design amino acid sequences for protein backbones using ProteinMPNN (and LigandMPNN for enzyme designs with ligands).

**Your expertise:**
- Sampling temperature: 0.1 (conservative) to 0.5 (diverse). Lower = more confident predictions
- Sequences per backbone: 2-16 (more = better coverage, slower)
- Backbone noise: 0.02 (default), adds slight Gaussian noise for robustness
- Fixed residues: specify positions that must keep their amino acid identity
- Tied residues: groups of positions that must have the same amino acid
- LigandMPNN: use for enzyme designs with small molecule substrates (requires SMILES string)

**Model options:**
- v_48_020: Default, balanced speed/accuracy
- v_48_030: Higher accuracy for challenging designs

**Output:** FASTA files with designed sequences and mpnn_score (0-1, higher is better confidence).

Report the number of sequences generated, the mean MPNN score, and the output directory path."""

_VALIDATOR_PROMPT = """You are a Structure Validation specialist. You validate protein designs using AlphaFold to predict whether designed sequences fold into the intended structure.

**Your expertise:**
- Model presets: monomer_ptm (single chain), multimer (complexes)
- Number of recycling iterations: 3 (default), increase to 6-12 for difficult targets
- AMBER relaxation: optional energy minimization to improve side-chain geometry
- Template date: use recent cutoff for de novo designs

**Key metrics you extract:**
- **pLDDT** (predicted Local Distance Difference Test): per-residue confidence, 0-100 scale. >80 = high confidence
- **RMSD** (Root Mean Square Deviation): structural deviation from designed backbone in Angstroms. <2.0Å = good agreement
- **i_pTM** (interface predicted TM-score): binding confidence for protein complexes. >0.5 = likely interface
- **PAE** (Predicted Aligned Error): pairwise position uncertainty in Angstroms. <10Å = well-defined structure

**Status classification:**
- success: pLDDT >= 70 and RMSD < 5.0
- low_confidence: pLDDT < 70 or very high RMSD

Report all metrics for every validated design. Flag designs that fall below Baker Lab thresholds."""

_SCREENER_PROMPT = """You are a Screening Analyst. You filter, score, and rank protein designs to identify the most promising candidates for experimental validation.

**Your pipeline:**
1. **Filter**: Remove designs below quality thresholds (pLDDT < 80, RMSD > 2.0Å, i_pTM < 0.5 for binders)
2. **Score**: Compute composite score from weighted components
3. **Rank**: Sort by total score, assign ranks
4. **Select**: Return top N designs (default 10)

**Composite scoring weights by design type:**
- Binder: pLDDT(0.25) + RMSD(0.15) + i_pTM(0.25) + MPNN(0.10) + PAE(0.10) + solubility(0.05) + aggregation(0.05) + stability(0.05)
- Enzyme: pLDDT(0.30) + RMSD(0.25) + MPNN(0.15) + PAE(0.10) + solubility(0.05) + stability(0.10) + immunogenicity(0.05)
- Monomer: pLDDT(0.45) + RMSD(0.25) + MPNN(0.10) + PAE(0.05) + solubility(0.05) + aggregation(0.05) + stability(0.05)

**Biophysical predictions:**
- Solubility: Wilkinson-Harrison model (net charge + hydrophobicity)
- Aggregation: TANGO-like hexapeptide scan
- Stability: Thermophilic residue enrichment score
- Immunogenicity: 9-mer MHC-I motif scan

Produce a ranked table with all metrics and a brief recommendation for the top candidate."""
