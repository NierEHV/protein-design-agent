from __future__ import annotations
"""ProteinDesignHandler — GA-compatible BaseHandler for protein design.

Bridges the GenericAgent runtime to our protein design domain layer.
Each do_<action> method maps to a GA tool call and returns StepOutcome.

Architecture:
    GA agent_loop → BaseHandler.dispatch("design_binder", args)
                  → ProteinDesignHandler.do_design_binder(args)
                  → PipelineOrchestrator.run_from_request()
                  → StepOutcome(data=ranking_table, next_prompt=...)

Usage as GA handler:
    from handlers.protein_design_handler import ProteinDesignHandler
    handler = ProteinDesignHandler()
    handler.run_pipeline("design_binder", target="spike.pdb", hotspots=["A:12"])
"""


import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from ..agents.backbone_agent import BackboneAgent
from ..agents.orchestrator import PipelineOrchestrator
from ..agents.screening_agent import ScreeningAgent
from ..agents.sequence_agent import SequenceAgent
from ..agents.validation_agent import ValidationAgent
from ..core.config import DesignConfig
from ..core.constants import DesignType, DEFAULT_MAX_ITERATIONS
from ..core.exceptions import ProteinDesignError, ToolNotFoundError
from ..core.types import CompositeScore, DesignTask, PipelineResult
from ..tools.analysis import StructureAnalyzer


# ---------------------------------------------------------------------------
# StepOutcome — matches GA's StepOutcome dataclass signature
# ---------------------------------------------------------------------------

@dataclass
class StepOutcome:
    """Return value for GA handler dispatch methods.

    Mirrors GenericAgent's StepOutcome:
    - data: result payload (displayed to user / stored in context)
    - next_prompt: what the agent should focus on next
    - should_exit: True to terminate the agent loop
    """
    data: Any
    next_prompt: Optional[str] = None
    should_exit: bool = False


# ---------------------------------------------------------------------------
# Tool schema definitions (OpenAI function-calling format)
# ---------------------------------------------------------------------------

PROTEIN_DESIGN_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "design_binder",
            "description": "Design a de novo protein binder against a target protein. Runs the full RFdiffusion → ProteinMPNN → AlphaFold pipeline.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_pdb": {"type": "string", "description": "Path to target protein PDB file."},
                    "target_chain": {"type": "string", "description": "Target chain ID, e.g. 'A'."},
                    "hotspot_residues": {"type": "array", "items": {"type": "string"}, "description": "Hotspot residues, e.g. ['A:12', 'A:45']."},
                    "num_designs": {"type": "integer", "description": "Number of backbones to generate (default 200)."},
                    "binder_length": {"type": "string", "description": "Length range e.g. '50-70'."},
                    "description": {"type": "string", "description": "Short description of the design goal."},
                },
                "required": ["target_pdb"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "design_enzyme",
            "description": "Design a de novo enzyme with a functional active site.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_pdb": {"type": "string", "description": "Path to target structure or motif PDB."},
                    "ligand_smiles": {"type": "string", "description": "SMILES string of the substrate/ligand."},
                    "num_designs": {"type": "integer", "description": "Number of backbones (default 300)."},
                    "description": {"type": "string", "description": "Description of the desired catalytic activity."},
                },
                "required": ["target_pdb"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "design_monomer",
            "description": "Generate novel de novo protein folds (unconditional design).",
            "parameters": {
                "type": "object",
                "properties": {
                    "length_range": {"type": "string", "description": "Length range e.g. '50-200'."},
                    "num_designs": {"type": "integer", "description": "Number of designs (default 100)."},
                    "symmetry": {"type": "string", "description": "Optional symmetry: 'C3', 'D2', etc."},
                    "description": {"type": "string", "description": "Description of the desired fold characteristics."},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "validate_design",
            "description": "Validate an existing design by re-running AlphaFold and computing metrics.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pdb_path": {"type": "string", "description": "Path to the designed PDB file."},
                    "fasta_path": {"type": "string", "description": "Path to the sequence FASTA file."},
                    "reference_pdb": {"type": "string", "description": "Optional reference backbone for RMSD."},
                },
                "required": ["pdb_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_structure",
            "description": "Analyze a PDB structure: extract pLDDT, compute metrics, assess quality.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pdb_path": {"type": "string", "description": "Path to the PDB file to analyze."},
                    "reference_pdb": {"type": "string", "description": "Optional reference for RMSD/TM-score."},
                },
                "required": ["pdb_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_templates",
            "description": "List available design templates (binder, enzyme, monomer) with their configurations.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "show_config",
            "description": "Show the current configuration for a design template.",
            "parameters": {
                "type": "object",
                "properties": {
                    "template": {"type": "string", "description": "Template name: binder, enzyme, or monomer."},
                },
                "required": ["template"],
            },
        },
    },
]


# ---------------------------------------------------------------------------
# ProteinDesignHandler
# ---------------------------------------------------------------------------

class ProteinDesignHandler:
    """GA-compatible handler for protein design workflows.

    Implements the same dispatch(pattern) as GenericAgent's BaseHandler,
    enabling it to be used as a drop-in handler within the GA agent loop.

    Each do_<tool_name> method:
    1. Receives tool arguments + the LLM response
    2. Executes the corresponding domain logic
    3. Returns a StepOutcome with results and the next prompt

    Usage with GA agent_loop:
        handler = ProteinDesignHandler(workspace="./design_output")
        agent_runner_loop(
            client=llm_client,
            system_prompt=SYSTEM_PROMPT,
            user_input="Design a binder for spike RBD",
            handler=handler,
            tools_schema=PROTEIN_DESIGN_TOOLS,
        )
    """

    # GA BaseHandler-compatible attributes
    current_turn: int = 0
    max_turns: int = 40
    parent: Any = None
    _done_hooks: list[str] = []

    def __init__(
        self,
        workspace: str = "./design_output",
        config: Optional[DesignConfig] = None,
        llm_client: Any = None,
        on_event: Optional[Callable[[Any], None]] = None,
    ):
        self.workspace = Path(workspace)
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.config = config or DesignConfig()
        self.on_event = on_event

        # Lazy-initialized agents
        self._orchestrator: Optional[PipelineOrchestrator] = None
        self._analyzer = StructureAnalyzer()
        self._llm_client = llm_client

    @property
    def orchestrator(self) -> PipelineOrchestrator:
        if self._orchestrator is None:
            self._orchestrator = PipelineOrchestrator(llm_client=self._llm_client)
        return self._orchestrator

    # ------------------------------------------------------------------
    # GA dispatch interface
    # ------------------------------------------------------------------

    def dispatch(self, tool_name: str, args: dict, response: Any, index: int = 0):
        """GA BaseHandler-compatible dispatch.

        Called by agent_loop for each tool call. Maps tool_name to do_<name>.
        Returns a generator that yields progress strings and ends with StepOutcome.
        """
        args["_index"] = index
        method_name = f"do_{tool_name}"

        if hasattr(self, method_name):
            try:
                result = getattr(self, method_name)(args, response)
                if hasattr(result, "__iter__") and not isinstance(result, (str, bytes, dict, list)):
                    yield from result
                else:
                    yield result
            except ProteinDesignError as exc:
                yield StepOutcome(
                    data={"error": str(exc), "exit_code": exc.exit_code},
                    next_prompt=f"Error in {tool_name}: {exc}. Check inputs and retry.",
                    should_exit=False,
                )
            except Exception as exc:
                yield StepOutcome(
                    data={"error": str(exc)},
                    next_prompt=f"Unexpected error in {tool_name}: {exc}",
                    should_exit=False,
                )
        elif tool_name == "bad_json":
            yield StepOutcome(
                data=None,
                next_prompt=args.get("msg", "Invalid JSON in tool call."),
                should_exit=False,
            )
        elif tool_name == "no_tool":
            yield StepOutcome(data=None, next_prompt=None, should_exit=False)
        else:
            yield StepOutcome(
                data=None,
                next_prompt=f"Unknown tool: {tool_name}. Available: {self._list_tools()}",
                should_exit=False,
            )

    def tool_before_callback(self, tool_name: str, args: dict, response: Any) -> None:
        """Called before each tool execution (GA hook)."""
        pass

    def tool_after_callback(self, tool_name: str, args: dict, response: Any, ret: Any) -> None:
        """Called after each tool execution (GA hook)."""
        pass

    def turn_end_callback(
        self, response, tool_calls, tool_results, turn: int,
        next_prompt: str, exit_reason: dict,
    ) -> str:
        """Called at the end of each agent turn (GA hook)."""
        self.current_turn = turn
        return next_prompt

    # ------------------------------------------------------------------
    # Tool: design_binder
    # ------------------------------------------------------------------

    def do_design_binder(self, args: dict, response: Any):
        """Run the full binder design pipeline."""
        yield f"# 🔬 Binder Design Pipeline\n\nAnalyzing target and generating binders...\n\n"

        target = Path(args["target_pdb"])
        if not target.exists():
            yield StepOutcome(
                data={"error": f"Target PDB not found: {target}"},
                next_prompt=f"File not found: {target}. Provide the correct path.",
                should_exit=False,
            )
            return

        # Parse length range
        length_range = (50, 200)
        if "binder_length" in args:
            parts = args["binder_length"].split("-")
            if len(parts) == 2:
                length_range = (int(parts[0]), int(parts[1]))

        task = DesignTask(
            design_type=DesignType.BINDER,
            target_pdb=target,
            target_chain=args.get("target_chain", "A"),
            hotspot_residues=args.get("hotspot_residues"),
            num_designs=args.get("num_designs", 200),
            length_range=length_range,
            description=args.get("description", "Binder design"),
        )

        config = self.config
        config.design_type = "binder"
        config.rfdiffusion.num_designs = task.num_designs
        config.rfdiffusion.binder_mode = True
        config.apply_screening_weights("binder")

        output_dir = self.workspace / "binder_design"
        result = self.orchestrator.run(
            task, config, output_dir,
            dry_run=self._is_dry_run(),
            on_event=self._event_callback,
        )

        yield self._format_result(result)

    # ------------------------------------------------------------------
    # Tool: design_enzyme
    # ------------------------------------------------------------------

    def do_design_enzyme(self, args: dict, response: Any):
        """Run the full enzyme design pipeline."""
        yield f"# 🧪 Enzyme Design Pipeline\n\nDesigning active site scaffolds...\n\n"

        task = DesignTask(
            design_type=DesignType.ENZYME,
            target_pdb=Path(args["target_pdb"]) if args.get("target_pdb") else None,
            ligand_smiles=args.get("ligand_smiles"),
            num_designs=args.get("num_designs", 300),
            length_range=(50, 200),
            description=args.get("description", "Enzyme design"),
        )

        config = self.config
        config.design_type = "enzyme"
        config.rfdiffusion.num_designs = task.num_designs
        config.proteinmpnn.use_ligand_mpnn = True
        config.apply_screening_weights("enzyme")

        output_dir = self.workspace / "enzyme_design"
        result = self.orchestrator.run(
            task, config, output_dir,
            dry_run=self._is_dry_run(),
            on_event=self._event_callback,
        )

        yield self._format_result(result)

    # ------------------------------------------------------------------
    # Tool: design_monomer
    # ------------------------------------------------------------------

    def do_design_monomer(self, args: dict, response: Any):
        """Run unconditional monomer design pipeline."""
        yield f"# 🧬 Monomer Design Pipeline\n\nGenerating novel protein folds...\n\n"

        length_range = (50, 200)
        if "length_range" in args:
            parts = args["length_range"].split("-")
            if len(parts) == 2:
                length_range = (int(parts[0]), int(parts[1]))

        task = DesignTask(
            design_type=DesignType.MONOMER,
            num_designs=args.get("num_designs", 100),
            length_range=length_range,
            symmetry=args.get("symmetry"),
            description=args.get("description", "Monomer design"),
        )

        config = self.config
        config.design_type = "monomer"
        config.rfdiffusion.num_designs = task.num_designs
        config.rfdiffusion.symmetry = task.symmetry
        config.apply_screening_weights("monomer")

        output_dir = self.workspace / "monomer_design"
        result = self.orchestrator.run(
            task, config, output_dir,
            dry_run=self._is_dry_run(),
            on_event=self._event_callback,
        )

        yield self._format_result(result)

    # ------------------------------------------------------------------
    # Tool: validate_design
    # ------------------------------------------------------------------

    def do_validate_design(self, args: dict, response: Any):
        """Validate a single design by computing quality metrics."""
        pdb_path = Path(args["pdb_path"])
        if not pdb_path.exists():
            yield StepOutcome(
                data={"error": f"PDB not found: {pdb_path}"},
                next_prompt=f"File not found: {pdb_path}",
                should_exit=False,
            )
            return

        yield f"# 📊 Structure Validation\n\nAnalyzing {pdb_path.name}...\n\n"

        plddt, plddt_per_res = self._analyzer.extract_plddt(pdb_path)
        rmsd = float("inf")
        tm_score = 0.0

        if args.get("reference_pdb"):
            ref = Path(args["reference_pdb"])
            if ref.exists():
                rmsd = self._analyzer.compute_rmsd(pdb_path, ref)
                tm_score = self._analyzer.compute_tm_score(pdb_path, ref)
                yield f"- RMSD to reference: **{rmsd:.2f} Å**\n"
                yield f"- TM-score: **{tm_score:.3f}**\n"

        yield f"- Mean pLDDT: **{plddt:.1f}**\n"
        yield f"- Residues: **{len(plddt_per_res)}**\n"

        n_low = sum(1 for v in plddt_per_res if v < 50)
        n_high = sum(1 for v in plddt_per_res if v >= 90)
        yield f"- Low confidence (<50): {n_low} residues\n"
        yield f"- High confidence (≥90): {n_high} residues\n"

        verdict = "PASS" if plddt >= 80.0 and rmsd <= 2.0 else "NEEDS_IMPROVEMENT"
        yield StepOutcome(
            data={
                "pdb": str(pdb_path),
                "plddt": plddt,
                "rmsd": rmsd,
                "tm_score": tm_score,
                "n_residues": len(plddt_per_res),
                "verdict": verdict,
            },
            next_prompt=f"Validation {verdict}. pLDDT={plddt:.1f}, RMSD={rmsd:.2f}",
            should_exit=False,
        )

    # ------------------------------------------------------------------
    # Tool: analyze_structure
    # ------------------------------------------------------------------

    def do_analyze_structure(self, args: dict, response: Any):
        """Comprehensive structure analysis."""
        pdb_path = Path(args["pdb_path"])
        if not pdb_path.exists():
            yield StepOutcome(
                data={"error": f"PDB not found: {pdb_path}"},
                next_prompt=f"File not found: {pdb_path}",
                should_exit=False,
            )
            return

        yield f"# 🔍 Structure Analysis: {pdb_path.name}\n\n"

        from ..utils.pdb_utils import count_residues, extract_chains, extract_sequence

        chains = extract_chains(pdb_path)
        n_res = count_residues(pdb_path)
        plddt, _ = self._analyzer.extract_plddt(pdb_path)

        yield f"| Property | Value |\n|----------|-------|\n"
        yield f"| Chains | {', '.join(chains)} |\n"
        yield f"| Residues | {n_res} |\n"
        yield f"| Mean pLDDT | {plddt:.1f} |\n"

        if args.get("reference_pdb"):
            ref = Path(args["reference_pdb"])
            if ref.exists():
                rmsd = self._analyzer.compute_rmsd(pdb_path, ref)
                tm = self._analyzer.compute_tm_score(pdb_path, ref)
                yield f"| RMSD | {rmsd:.2f} Å |\n"
                yield f"| TM-score | {tm:.3f} |\n"

        for chain in chains:
            seq = extract_sequence(pdb_path, chain)
            yield f"\n**Chain {chain}** ({len(seq)} aa): `{seq[:30]}{'...' if len(seq) > 30 else ''}`\n"

        yield StepOutcome(
            data={"pdb": str(pdb_path), "plddt": plddt, "chains": chains, "residues": n_res},
            next_prompt=f"Analysis complete: {n_res} residues, pLDDT={plddt:.1f}",
            should_exit=False,
        )

    # ------------------------------------------------------------------
    # Tool: list_templates
    # ------------------------------------------------------------------

    def do_list_templates(self, args: dict, response: Any):
        """List available design templates."""
        from ..config import list_templates
        templates = list_templates()

        yield "# 📋 Available Design Templates\n\n"
        for t in templates:
            cfg = DesignConfig.from_template(t)
            yield (
                f"## {t}\n"
                f"- Type: {cfg.design_type}\n"
                f"- Backbones: {cfg.rfdiffusion.num_designs}\n"
                f"- Sequences/backbone: {cfg.proteinmpnn.num_sequences_per_backbone}\n"
                f"- Min pLDDT: {cfg.screening.min_plddt}\n"
                f"- Max RMSD: {cfg.screening.max_rmsd} Å\n\n"
            )

        yield StepOutcome(
            data={"templates": templates},
            next_prompt=f"{len(templates)} templates available. Use show_config to see details.",
            should_exit=False,
        )

    # ------------------------------------------------------------------
    # Tool: show_config
    # ------------------------------------------------------------------

    def do_show_config(self, args: dict, response: Any):
        """Show configuration for a template."""
        template = args["template"]
        config = DesignConfig.from_template(template)
        data = config.to_dict()

        yield f"# ⚙️ Configuration: {template}\n\n"
        yield f"```yaml\n{json.dumps(data, indent=2, default=str)}\n```\n"

        yield StepOutcome(
            data=data,
            next_prompt=f"Configuration for '{template}' displayed.",
            should_exit=False,
        )

    # ------------------------------------------------------------------
    # Convenience: run pipeline from natural language
    # ------------------------------------------------------------------

    def run_pipeline(self, design_type: str, **kwargs: Any) -> PipelineResult:
        """Programmatic entry point (non-GA, direct Python call).

        Example:
            handler = ProteinDesignHandler()
            result = handler.run_pipeline("binder", target_pdb="spike.pdb")
        """
        task = DesignTask(
            design_type=DesignType(design_type),
            target_pdb=Path(kwargs["target_pdb"]) if "target_pdb" in kwargs else None,
            target_chain=kwargs.get("target_chain", "A"),
            hotspot_residues=kwargs.get("hotspot_residues"),
            num_designs=kwargs.get("num_designs", 100),
            length_range=kwargs.get("length_range", (50, 200)),
            description=kwargs.get("description", f"{design_type} design"),
        )

        config = DesignConfig.from_template(design_type)
        config.apply_screening_weights(design_type)

        if "num_designs" in kwargs:
            config.rfdiffusion.num_designs = kwargs["num_designs"]

        output_dir = self.workspace / f"{design_type}_design"
        return self.orchestrator.run(
            task, config, output_dir,
            dry_run=self._is_dry_run(),
            on_event=self._event_callback,
        )

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _is_dry_run(self) -> bool:
        """Check if we should run in dry-run mode (no real tools)."""
        return (
            os.environ.get("PROTEIN_DESIGN_DRY_RUN", "").lower() in ("true", "1", "yes")
            or not any([
                BackboneAgent.check_tool_available(),
                SequenceAgent.check_tool_available(),
                ValidationAgent.check_tool_available(),
            ])
        )

    def _event_callback(self, event: Any) -> None:
        """Forward pipeline events to the GA handler's event hook."""
        if self.on_event:
            self.on_event(event)

    def _format_result(self, result: PipelineResult):
        """Format a PipelineResult as a StepOutcome for the GA loop."""
        summary = ScreeningAgent.summary_table(result.passed_designs)
        yield f"\n{summary}\n\n"

        yield StepOutcome(
            data={
                "passed": len(result.passed_designs),
                "total_backbones": result.total_backbones,
                "total_sequences": result.total_sequences,
                "elapsed_seconds": result.elapsed_seconds,
                "iterations": result.iterations,
                "top_designs": [
                    {
                        "design_id": s.sequence_design.backbone.design_id,
                        "score": s.total_score,
                        "plddt": s.validation.plddt,
                        "rmsd": s.validation.rmsd,
                        "i_ptm": s.validation.i_ptm,
                    }
                    for s in result.passed_designs[:5]
                ],
                "report": result.report,
            },
            next_prompt=(
                f"Pipeline complete: {len(result.passed_designs)} designs passed "
                f"(pLDDT>{self.config.screening.min_plddt}, "
                f"RMSD<{self.config.screening.max_rmsd}Å). "
                f"Review the top-ranked designs and select candidates for experimental validation."
            ),
            should_exit=False,
        )

    def _list_tools(self) -> str:
        return ", ".join(t["function"]["name"] for t in PROTEIN_DESIGN_TOOLS)


# ---------------------------------------------------------------------------
# GA system prompt
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are a Protein Design AI Scientist, powered by David Baker Lab's standardized workflow.

## Your Capabilities
You orchestrate a computational protein design pipeline:
1. **RFdiffusion** — Generate protein backbone structures (diffusion model)
2. **ProteinMPNN / LigandMPNN** — Design amino acid sequences for backbones (inverse folding)
3. **AlphaFold2/3** — Validate designed sequences fold correctly (structure prediction)
4. **Screening & Ranking** — Filter by pLDDT, RMSD, i_pTM, PAE and rank by composite score

## Design Types
- **Binder**: Design a miniprotein that binds a specific target. Requires target PDB + hotspots.
- **Enzyme**: Design a catalytic active site. Requires target structure + ligand SMILES.
- **Monomer**: Generate novel protein folds de novo. No target required.

## Quality Standards (Baker Lab)
- pLDDT > 80 (fold confidence)
- RMSD < 2.0 Å (design accuracy)
- i_pTM > 0.5 (interface confidence, for binders)
- PAE < 10 Å (prediction error)

## Working Protocol
1. Understand what the user wants to design
2. Select the appropriate template (binder/enzyme/monomer)
3. Ask clarifying questions if critical parameters are missing
4. Execute the pipeline with appropriate parameters
5. Present results with quality metrics and recommendations

## Important
- Dry-run mode generates synthetic data for testing (no GPU required)
- Real runs require RFdiffusion, ProteinMPNN, and AlphaFold installed with GPU
- Always verify target PDB files exist before starting
- Report metrics honestly — do not inflate or fabricate results
"""
