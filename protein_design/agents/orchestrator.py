from __future__ import annotations
"""PipelineOrchestrator — the master agent coordinating the design pipeline.

The ONLY LLM-powered agent in the system. Responsibilities:
1. Task analysis: parse natural language into structured DesignTask
2. Template selection: choose the appropriate config template
3. Pipeline execution: coordinate the 4 sub-agents
4. Report synthesis: generate human-readable design summaries

When no LLM is available, falls back to keyword-based parsing.
"""


import json
import time
from pathlib import Path
from typing import Any, Callable, Optional

from ..core.config import DesignConfig
from ..core.constants import DesignType, DEFAULT_MAX_ITERATIONS
from ..core.events import (
    PipelineEvent,
    pipeline_completed,
    pipeline_started,
)
from ..core.exceptions import ConfigError, PipelineError
from ..core.types import (
    CompositeScore,
    DesignTask,
    PipelineResult,
)
from ..pipeline.engine import LoopbackRule, Pipeline
from ..pipeline.state import PipelineState, compute_config_hash
from ..pipeline.steps import (
    make_backbone_stage,
    make_loopback_rule,
    make_screening_stage,
    make_sequence_stage,
    make_validation_stage,
)
from .backbone_agent import BackboneAgent
from .screening_agent import ScreeningAgent
from .sequence_agent import SequenceAgent
from .validation_agent import ValidationAgent


class PipelineOrchestrator:
    """Master orchestrator for the protein design workflow.

    Usage:
        orch = PipelineOrchestrator()
        result = orch.run_from_request(
            "Design a binder for the spike RBD, targeting residues 319-541",
            template="binder",
        )
        print(result.report)

        # Or with structured input:
        task = DesignTask(design_type=DesignType.BINDER, ...)
        result = orch.run(task, DesignConfig.from_template("binder"))
    """

    def __init__(
        self,
        llm_client: Any = None,
        backbone_agent: Optional[BackboneAgent] = None,
        sequence_agent: Optional[SequenceAgent] = None,
        validation_agent: Optional[ValidationAgent] = None,
        screening_agent: Optional[ScreeningAgent] = None,
    ):
        self.llm_client = llm_client
        self.backbone = backbone_agent or BackboneAgent()
        self.sequence = sequence_agent or SequenceAgent()
        self.validation = validation_agent or ValidationAgent()
        self.screening = screening_agent or ScreeningAgent()

        # Current state
        self._current_state: Optional[PipelineState] = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run_from_request(
        self,
        user_request: str,
        template: str = "binder",
        config: Optional[DesignConfig] = None,
        output_dir: Optional[Path] = None,
        dry_run: bool = False,
        use_gpu: bool = True,
        on_event: Optional[Callable[[PipelineEvent], None]] = None,
    ) -> PipelineResult:
        """Parse a natural language request and run the pipeline.

        Args:
            user_request: Natural language design request.
            template: Config template name (binder/enzyme/monomer).
            config: Optional DesignConfig override.
            output_dir: Output directory.
            dry_run: Mock mode — no real computation.
            use_gpu: Request GPU for real runs.
            on_event: Progress callback.

        Returns:
            PipelineResult with ranked designs and report.
        """
        # 1. Parse request into DesignTask
        task = self.analyze_task(user_request)

        # 2. Load config
        if config is None:
            config = DesignConfig.from_template(template)
        config.apply_screening_weights(task.design_type.value)

        output_dir = output_dir or Path(config.output_dir)
        output_dir = Path(output_dir)

        return self.run(task, config, output_dir, dry_run, use_gpu, on_event)

    def run(
        self,
        task: DesignTask,
        config: DesignConfig,
        output_dir: Optional[Path] = None,
        dry_run: bool = False,
        use_gpu: bool = True,
        on_event: Optional[Callable[[PipelineEvent], None]] = None,
    ) -> PipelineResult:
        """Execute the full design pipeline for a structured DesignTask.

        Builds a DAG pipeline, runs all stages, applies loopback if needed,
        and synthesizes a report.
        """
        output_dir = output_dir or Path(config.output_dir)
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        start_time = time.time()

        if on_event:
            on_event(pipeline_started(
                f"{task.design_type.value}: {task.description or 'unnamed'}"
            ))

        # Build the pipeline DAG
        pipeline = self._build_pipeline(config, output_dir, dry_run, use_gpu)

        # Run
        context = {"task": task, "config": config, "output_dir": output_dir}
        try:
            context = pipeline.run(
                context=context,
                use_gpu=use_gpu,
                on_event=on_event,
            )
        except PipelineError:
            # Checkpoint on failure
            self._save_checkpoint(pipeline, output_dir, task, config)
            raise

        # Collect results
        passed: list[CompositeScore] = context.get("screening_result", [])
        all_designs: list[CompositeScore] = context.get("screening_all", passed)
        iterations = pipeline._current_iteration + 1

        # Count stage results
        backbones = context.get("backbone_result", [])
        sequences = context.get("sequence_result", [])
        validations = context.get("validation_result", [])
        total_backbones = len(backbones) if isinstance(backbones, list) else 0
        total_sequences = len(sequences) if isinstance(sequences, list) else 0
        total_validated = len(validations) if isinstance(validations, list) else 0

        # Synthesize report
        report = self.synthesize_report(passed, task, output_dir)

        elapsed = time.time() - start_time

        if on_event:
            on_event(pipeline_completed(len(passed), len(all_designs), elapsed))

        return PipelineResult(
            task=task,
            passed_designs=passed,
            all_designs=all_designs,
            total_backbones=total_backbones,
            total_sequences=total_sequences,
            total_validated=total_validated,
            iterations=iterations,
            elapsed_seconds=elapsed,
            report=report,
        )

    def resume(
        self,
        checkpoint_path: Path,
        config: Optional[DesignConfig] = None,
        dry_run: bool = False,
        use_gpu: bool = True,
        on_event: Optional[Callable[[PipelineEvent], None]] = None,
    ) -> PipelineResult:
        """Resume a pipeline from a checkpoint file."""
        state = PipelineState.load(checkpoint_path)
        if state.task is None:
            raise ConfigError("Checkpoint has no task — cannot resume")

        if config is None:
            config = DesignConfig()

        output_dir = Path(config.output_dir)
        return self.run(state.task, config, output_dir, dry_run, use_gpu, on_event)

    # ------------------------------------------------------------------
    # Task analysis (LLM-powered, with fallback)
    # ------------------------------------------------------------------

    def analyze_task(self, user_request: str) -> DesignTask:
        """Parse a natural language request into a structured DesignTask.

        Uses LLM if available; falls back to keyword-based parsing.
        """
        if self.llm_client is not None:
            return self._analyze_with_llm(user_request)
        return self._analyze_keywords(user_request)

    def _analyze_with_llm(self, user_request: str) -> DesignTask:
        """Use LLM to extract DesignTask parameters from user text."""
        prompt = _TASK_ANALYSIS_PROMPT.format(user_request=user_request)

        try:
            response = self.llm_client.chat.completions.create(
                model=getattr(self.llm_client, "model", "gpt-4o"),
                temperature=0,
                messages=[{"role": "user", "content": prompt}],
            )
            content = response.choices[0].message.content
            # Extract JSON from the response
            data = self._extract_json(content)
            return DesignTask(
                design_type=DesignType(data.get("design_type", "monomer")),
                target_pdb=(
                    Path(data["target_pdb"]) if data.get("target_pdb") else None
                ),
                target_chain=data.get("target_chain"),
                hotspot_residues=data.get("hotspot_residues"),
                num_designs=data.get("num_designs", 100),
                length_range=tuple(data.get("length_range", (50, 200))),
                description=data.get("description", user_request),
            )
        except Exception:
            return self._analyze_keywords(user_request)

    def _analyze_keywords(self, user_request: str) -> DesignTask:
        """Fallback: keyword-based task parsing."""
        text = user_request.lower()

        # Detect design type
        if any(kw in text for kw in ("binder", "bind", "binding", "target", "靶标", "结合")):
            design_type = DesignType.BINDER
        elif any(kw in text for kw in ("enzyme", "enzyme", "catalytic", "active site", "酶", "催化")):
            design_type = DesignType.ENZYME
        elif any(kw in text for kw in ("oligomer", "symmetry", "对称", "寡聚")):
            design_type = DesignType.SYMMETRIC_OLIGOMER
        else:
            design_type = DesignType.MONOMER

        # Detect number of designs
        import re
        num_match = re.search(r"(\d+)\s*(designs|sequences|设计)", text)
        num_designs = int(num_match.group(1)) if num_match else 100

        # Detect length range
        length_match = re.search(r"(\d+)\s*[-–到]\s*(\d+)\s*(aa|residues|残基|aa)", text)
        length_range = (
            (int(length_match.group(1)), int(length_match.group(2)))
            if length_match else (50, 200)
        )

        return DesignTask(
            design_type=design_type,
            num_designs=num_designs,
            length_range=length_range,
            description=user_request,
        )

    # ------------------------------------------------------------------
    # Report synthesis
    # ------------------------------------------------------------------

    def synthesize_report(
        self,
        passed_designs: list[CompositeScore],
        task: DesignTask,
        output_dir: Path,
    ) -> str:
        """Generate a human-readable report of the top designs."""
        if not passed_designs:
            return (
                f"# Protein Design Report\n\n"
                f"**Task**: {task.description or task.design_type.value}\n"
                f"**Result**: No designs passed quality thresholds.\n"
                f"**Output**: {output_dir}\n"
            )

        # Use LLM for a richer report if available
        if self.llm_client is not None:
            return self._synthesize_with_llm(passed_designs, task, output_dir)
        return self._synthesize_template(passed_designs, task, output_dir)

    def _synthesize_with_llm(
        self,
        passed_designs: list[CompositeScore],
        task: DesignTask,
        output_dir: Path,
    ) -> str:
        """Generate a natural language report using LLM."""
        top_summaries = []
        for s in passed_designs[:5]:
            top_summaries.append(
                f"  - {s.sequence_design.backbone.design_id}: "
                f"score={s.total_score:.3f}, pLDDT={s.validation.plddt:.1f}, "
                f"RMSD={s.validation.rmsd:.2f}Å"
            )

        prompt = _REPORT_PROMPT.format(
            task_desc=task.description or task.design_type.value,
            design_type=task.design_type.value,
            num_passed=len(passed_designs),
            top_designs="\n".join(top_summaries),
            output_dir=str(output_dir),
        )

        try:
            response = self.llm_client.chat.completions.create(
                model=getattr(self.llm_client, "model", "gpt-4o"),
                temperature=0.3,
                messages=[{"role": "user", "content": prompt}],
            )
            return response.choices[0].message.content
        except Exception:
            return self._synthesize_template(passed_designs, task, output_dir)

    def _synthesize_template(
        self,
        passed_designs: list[CompositeScore],
        task: DesignTask,
        output_dir: Path,
    ) -> str:
        """Template-based report (no LLM required)."""
        lines = [
            "# Protein Design Report",
            "",
            f"**Design Type**: {task.design_type.value}",
            f"**Description**: {task.description or 'N/A'}",
            f"**Designs Passing**: {len(passed_designs)}",
            f"**Output Directory**: {output_dir}",
            "",
            "## Top Ranked Designs",
            "",
            "| Rank | Design ID | Score | pLDDT | RMSD (Å) | i_pTM | PAE |",
            "|------|-----------|-------|-------|----------|-------|-----|",
        ]
        for s in passed_designs[:10]:
            lines.append(
                f"| {s.rank} | {s.sequence_design.backbone.design_id} "
                f"| {s.total_score:.3f} | {s.validation.plddt:.1f} "
                f"| {s.validation.rmsd:.2f} | {s.validation.i_ptm:.3f} "
                f"| {s.validation.pae:.2f} |"
            )
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _build_pipeline(
        self,
        config: DesignConfig,
        output_dir: Path,
        dry_run: bool,
        use_gpu: bool,
    ) -> Pipeline:
        """Assemble the pipeline DAG from configured agents."""
        backbone_output = output_dir / "backbones"
        seq_output = output_dir / "sequences"
        val_output = output_dir / "validation"

        pipeline = Pipeline(name=f"protein_design_{config.design_type}")

        # Stage 1: Backbone generation
        pipeline.add_stage(
            "backbone",
            make_backbone_stage(self.backbone, config.rfdiffusion, dry_run),
            depends_on=[],
            gpu_beneficial=True,
        )

        # Stage 2: Sequence design
        pipeline.add_stage(
            "sequence",
            make_sequence_stage(self.sequence, config.proteinmpnn, dry_run),
            depends_on=["backbone"],
            gpu_beneficial=True,
        )

        # Stage 3: Structure validation
        pipeline.add_stage(
            "validation",
            make_validation_stage(self.validation, config.alphafold, dry_run),
            depends_on=["sequence"],
            gpu_beneficial=True,
        )

        # Stage 4: Screening
        pipeline.add_stage(
            "screening",
            make_screening_stage(self.screening, config.screening),
            depends_on=["validation"],
        )

        # Feedback loop: if too few pass, re-run from backbone
        pipeline.add_loopback(make_loopback_rule(
            min_designs=config.screening.min_designs_to_pass,
            max_iterations=config.max_iterations,
        ))

        pipeline.resolve()
        return pipeline

    def _save_checkpoint(
        self,
        pipeline: Pipeline,
        output_dir: Path,
        task: DesignTask,
        config: DesignConfig,
    ) -> None:
        """Save a checkpoint for potential resume."""
        checkpoint_path = output_dir / "checkpoint.json"
        pipeline.save_checkpoint(checkpoint_path)

        state = PipelineState(
            task=task,
            config_hash=compute_config_hash(config),
            iteration=pipeline._current_iteration,
        )
        state.save(output_dir / "pipeline_state.json")

    @staticmethod
    def _extract_json(text: str) -> dict[str, Any]:
        """Extract JSON from LLM response (may be wrapped in markdown)."""
        # Try to find JSON block
        text = text.strip()
        if text.startswith("```"):
            lines = text.split("\n")
            text = "\n".join(lines[1:-1]) if lines[-1].strip() == "```" else text
        return json.loads(text)


# ---------------------------------------------------------------------------
# LLM prompts
# ---------------------------------------------------------------------------

_TASK_ANALYSIS_PROMPT = """You are a protein design task analyzer. Extract structured parameters from the user's request.

Return ONLY a JSON object with these fields:
- design_type: "binder" | "enzyme" | "monomer" | "motif_scaffolding" | "symmetric_oligomer"
- target_pdb: path to target PDB file (or null)
- target_chain: target chain ID (or null)
- hotspot_residues: list of "chain:resnum" strings (or null)
- num_designs: integer number of designs to generate (default 100)
- length_range: [min_length, max_length] (default [50, 200])
- ligand_smiles: SMILES string for ligand (enzyme design, or null)
- symmetry: symmetry group (e.g., "C3", "D2", or null)
- description: concise description of the design goal

User request:
{user_request}

JSON:"""

_REPORT_PROMPT = """You are a protein design scientist. Write a concise report summarizing the results of a computational protein design run.

Design task: {task_desc}
Design type: {design_type}
Number of designs passing quality filters: {num_passed}
Output directory: {output_dir}

Top designs:
{top_designs}

Write a 2-3 paragraph report covering:
1. What was designed and how many candidates passed
2. The quality metrics of the best designs
3. Suggested next steps for experimental validation

Be specific and scientific. Use the metric values in your analysis."""
