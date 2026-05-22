from __future__ import annotations
"""ScreeningAgent — filters, scores, and ranks protein designs.

Non-LLM agent. Takes validation results and applies quality thresholds,
computes composite scores (including biophysical properties), and returns
ranked designs.
"""


from typing import Callable, Optional

from ..core.config import ScreeningConfig
from ..core.events import (
    PipelineEvent,
    design_passed,
    stage_completed,
    stage_started,
)
from ..core.types import CompositeScore, ValidationResult
from ..tools.analysis import StructureAnalyzer
from ..tools.biophysical import BiophysicalPredictor


class ScreeningAgent:
    """Agent responsible for design filtering, scoring, and ranking.

    Applies configurable quality thresholds and computes composite scores
    to identify the best designs for experimental validation.

    Usage:
        agent = ScreeningAgent()
        passed, rejected = agent.execute(validation_results, config)
    """

    def __init__(self) -> None:
        self.analyzer = StructureAnalyzer()
        self.biophysical = BiophysicalPredictor()

    def execute(
        self,
        validation_results: list[ValidationResult],
        config: ScreeningConfig,
        on_event: Optional[Callable[[PipelineEvent], None]] = None,
    ) -> tuple[list[CompositeScore], list[CompositeScore]]:
        """Screen, score, and rank validation results.

        Args:
            validation_results: Results from AlphaFold validation.
            config: Screening thresholds and weights.
            on_event: Optional callback for progress events.

        Returns:
            (passed_designs, rejected_designs) — each as CompositeScore lists.
        """
        if on_event:
            on_event(stage_started(
                "screening",
                f"Filtering {len(validation_results)} designs "
                f"(pLDDT>{config.min_plddt}, RMSD<{config.max_rmsd}, "
                f"i_pTM>{config.min_i_ptm})"
            ))

        passed: list[CompositeScore] = []
        rejected: list[CompositeScore] = []

        for result in validation_results:
            score = self._compute_composite_score(result, config)

            if self._passes_thresholds(result, config):
                passed.append(score)
                if on_event:
                    on_event(design_passed(
                        result.sequence_design.backbone.design_id,
                        score.total_score,
                    ))
            else:
                rejected.append(score)

        # Sort by total score (descending)
        passed.sort(key=lambda s: s.total_score, reverse=True)
        rejected.sort(key=lambda s: s.total_score, reverse=True)

        # Assign ranks
        for rank, s in enumerate(passed, 1):
            passed[rank - 1] = CompositeScore(
                sequence_design=s.sequence_design,
                validation=s.validation,
                total_score=s.total_score,
                component_scores=s.component_scores,
                rank=rank,
                biophysical=s.biophysical,
            )

        # Truncate to top_n
        passed = passed[:config.top_n]

        if on_event:
            on_event(stage_completed(
                "screening",
                len(passed),
                f"{len(passed)} passed, {len(rejected)} rejected "
                f"(threshold: {config.min_designs_to_pass})"
            ))

        return passed, rejected

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _passes_thresholds(
        self,
        result: ValidationResult,
        config: ScreeningConfig,
    ) -> bool:
        """Check if a validation result passes all quality thresholds."""
        if result.plddt < config.min_plddt:
            return False
        if result.rmsd > config.max_rmsd:
            return False
        if config.min_i_ptm > 0 and result.i_ptm < config.min_i_ptm:
            return False
        if result.pae > config.max_pae:
            return False
        return True

    def _compute_composite_score(
        self,
        result: ValidationResult,
        config: ScreeningConfig,
    ) -> CompositeScore:
        """Compute a weighted composite score for a design.

        Normalizes each metric to [0, 1] and applies configurable weights.
        Includes biophysical properties (solubility, aggregation, stability,
        immunogenicity) when enabled.
        """
        weights = config.score_weights or {
            "plddt": 0.50,
            "rmsd": 0.30,
            "mpnn_score": 0.10,
            "pae": 0.10,
        }

        components: dict[str, float] = {}

        if "plddt" in weights:
            components["plddt"] = self.analyzer.normalize_score(
                result.plddt, "plddt"
            )

        if "rmsd" in weights:
            components["rmsd"] = self.analyzer.normalize_score(
                result.rmsd, "rmsd", invert=True
            )

        if "i_ptm" in weights:
            components["i_ptm"] = self.analyzer.normalize_score(
                result.i_ptm, "i_ptm"
            )

        if "pae" in weights:
            components["pae"] = self.analyzer.normalize_score(
                result.pae, "pae", invert=True
            )

        if "mpnn_score" in weights:
            components["mpnn_score"] = self.analyzer.normalize_score(
                result.sequence_design.mpnn_score, "mpnn_score"
            )

        # Biophysical predictions
        sequence = result.sequence_design.sequence
        biophys = self.biophysical.predict_all(sequence)

        bp_map = {
            "solubility": biophys.solubility,
            "aggregation": biophys.aggregation,
            "stability": biophys.stability,
            "immunogenicity": biophys.immunogenicity,
        }
        for metric, value in bp_map.items():
            if metric in weights:
                components[metric] = self.analyzer.normalize_score(
                    value, metric
                )

        total = sum(
            components[k] * weights.get(k, 0.0)
            for k in components
        )

        return CompositeScore(
            sequence_design=result.sequence_design,
            validation=result,
            total_score=total,
            component_scores=components,
            rank=0,
            biophysical=biophys,
        )

    @staticmethod
    def filter_by_metric(
        results: list[ValidationResult],
        metric: str,
        min_value: float = 0.0,
        max_value: float = float("inf"),
    ) -> list[ValidationResult]:
        """Convenience: filter results by a single metric threshold.

        Example:
            good_folds = ScreeningAgent.filter_by_metric(
                results, "plddt", min_value=80.0
            )
        """
        filtered: list[ValidationResult] = []
        for r in results:
            value = getattr(r, metric, None)
            if value is None:
                continue
            if min_value <= value <= max_value:
                filtered.append(r)
        return filtered

    @staticmethod
    def summary_table(
        passed: list[CompositeScore],
    ) -> str:
        """Generate a tabular summary of top-ranked designs."""
        header = (
            f"{'Rank':<6} {'Design ID':<16} {'Score':<8} "
            f"{'pLDDT':<8} {'RMSD':<8} {'i_pTM':<8} {'PAE':<8}"
        )
        lines = [header, "-" * len(header)]
        for s in passed:
            lines.append(
                f"{s.rank:<6} "
                f"{s.sequence_design.backbone.design_id:<16} "
                f"{s.total_score:<8.3f} "
                f"{s.validation.plddt:<8.1f} "
                f"{s.validation.rmsd:<8.2f} "
                f"{s.validation.i_ptm:<8.3f} "
                f"{s.validation.pae:<8.2f}"
            )
        return "\n".join(lines)
