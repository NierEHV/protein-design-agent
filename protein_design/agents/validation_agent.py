from __future__ import annotations
"""ValidationAgent — wraps AlphaFold for structure validation.

Non-LLM agent. Predicts whether designed sequences fold into the intended
structure and extracts quality metrics for downstream screening.
"""


from pathlib import Path
from typing import Callable, Optional

from ..core.config import AlphaFoldConfig
from ..core.events import PipelineEvent, stage_completed, stage_started
from ..core.types import SequenceDesign, ValidationResult
from ..tools.alphafold import AlphaFoldWrapper


class ValidationAgent:
    """Agent responsible for structure validation via AlphaFold.

    Takes sequence designs and predicts their 3D structures, extracting
    quality metrics: pLDDT, RMSD, i_pTM, and PAE.

    Usage:
        agent = ValidationAgent()
        results = agent.execute(sequence_designs, config)
    """

    def __init__(self, wrapper: Optional[AlphaFoldWrapper] = None):
        self.wrapper = wrapper or AlphaFoldWrapper()

    def execute(
        self,
        sequence_designs: list[SequenceDesign],
        config: AlphaFoldConfig,
        output_dir: Optional[Path] = None,
        dry_run: bool = False,
        use_gpu: bool = True,
        on_event: Optional[Callable[[PipelineEvent], None]] = None,
    ) -> list[ValidationResult]:
        """Run structure validation on a batch of sequence designs.

        Args:
            sequence_designs: Sequences to validate.
            config: AlphaFold configuration.
            output_dir: Output directory for predictions.
            dry_run: If True, generate synthetic metrics (no GPU needed).
            use_gpu: Whether to request GPU execution.
            on_event: Optional callback for progress events.

        Returns:
            List of ValidationResult objects with quality metrics.
        """
        output_dir = output_dir or Path("./design_output/validation")
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        if on_event:
            on_event(stage_started(
                "validation",
                f"Validating {len(sequence_designs)} designs "
                f"(model={config.model_preset}, dry_run={dry_run})"
            ))

        if dry_run or not self.wrapper.check_available(config.alphafold_dir):
            results = self.wrapper.run_dry(
                sequence_designs, config, output_dir, use_gpu
            )
        else:
            results = self.wrapper.run(
                sequence_designs, config, output_dir, use_gpu
            )

        if on_event:
            on_event(stage_completed("validation", len(results)))

        return results

    @staticmethod
    def check_tool_available(install_dir: str = "") -> bool:
        """Check if AlphaFold is installed and accessible."""
        return AlphaFoldWrapper.check_available(install_dir)

    @staticmethod
    def compute_rmsd_batch(
        results: list[ValidationResult],
    ) -> list[ValidationResult]:
        """Post-process: compute RMSD to original backbone for all results.

        Uses StructureAnalyzer to align each predicted structure to the
        original backbone and compute Cα RMSD.
        """
        from ..tools.analysis import StructureAnalyzer

        analyzer = StructureAnalyzer()
        updated: list[ValidationResult] = []

        for result in results:
            backbone_path = result.sequence_design.backbone.pdb_path
            if backbone_path.exists():
                try:
                    rmsd = analyzer.compute_rmsd(
                        result.predicted_pdb,
                        backbone_path,
                    )
                    updated.append(ValidationResult(
                        sequence_design=result.sequence_design,
                        predicted_pdb=result.predicted_pdb,
                        plddt=result.plddt,
                        plddt_per_residue=result.plddt_per_residue,
                        rmsd=rmsd,
                        i_ptm=result.i_ptm,
                        pae=result.pae,
                        pae_matrix_path=result.pae_matrix_path,
                        tm_score=result.tm_score,
                        status=result.status,
                    ))
                except (OSError, ValueError, RuntimeError):
                    updated.append(result)
            else:
                updated.append(result)

        return updated
