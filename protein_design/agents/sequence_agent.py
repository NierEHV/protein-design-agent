from __future__ import annotations
"""SequenceAgent — wraps ProteinMPNN/LigandMPNN for sequence design.

Non-LLM agent. Given a set of backbones, designs amino acid sequences
predicted to fold into each backbone structure.
"""


from pathlib import Path
from typing import Callable, Optional

from ..core.config import ProteinMPNNConfig
from ..core.events import PipelineEvent, stage_completed, stage_started
from ..core.types import Backbone, SequenceDesign
from ..tools.proteinmpnn import ProteinMPNNWrapper


class SequenceAgent:
    """Agent responsible for inverse-folding sequence design via ProteinMPNN.

    Takes backbone structures and returns sequence designs. Each backbone
    typically gets multiple sequence variants based on the sampling temperature.

    Usage:
        agent = SequenceAgent()
        sequences = agent.execute(backbones, config, output_dir=Path("./seqs"))
    """

    def __init__(self, wrapper: Optional[ProteinMPNNWrapper] = None):
        self.wrapper = wrapper or ProteinMPNNWrapper()

    def execute(
        self,
        backbones: list[Backbone],
        config: ProteinMPNNConfig,
        output_dir: Optional[Path] = None,
        dry_run: bool = False,
        use_gpu: bool = True,
        on_event: Optional[Callable[[PipelineEvent], None]] = None,
    ) -> list[SequenceDesign]:
        """Execute sequence design for a batch of backbones.

        Args:
            backbones: Backbone structures to design sequences for.
            config: ProteinMPNN configuration.
            output_dir: Output directory.
            dry_run: If True, generate random sequences (no GPU needed).
            use_gpu: Whether to request GPU execution.
            on_event: Optional callback for progress events.

        Returns:
            List of SequenceDesign objects (n_backbones * n_seq_per_backbone).
        """
        output_dir = output_dir or Path("./design_output/sequences")
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        total = len(backbones) * config.num_sequences_per_backbone

        if on_event:
            on_event(stage_started(
                "sequence",
                f"Designing {total} sequences for {len(backbones)} backbones "
                f"(temp={config.sampling_temperature}, dry_run={dry_run})"
            ))

        if dry_run or not self.wrapper.check_available(config.proteinmpnn_dir):
            designs = self.wrapper.run_dry(backbones, config, output_dir, use_gpu)
        else:
            designs = self.wrapper.run(backbones, config, output_dir, use_gpu)

        if on_event:
            on_event(stage_completed("sequence", len(designs)))

        return designs

    @staticmethod
    def check_tool_available(install_dir: str = "") -> bool:
        """Check if ProteinMPNN is installed and accessible."""
        return ProteinMPNNWrapper.check_available(install_dir)
