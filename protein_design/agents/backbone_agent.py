from __future__ import annotations
"""BackboneAgent — wraps RFdiffusion for backbone generation.

Non-LLM agent. Executes RFdiffusion based on a structured DesignTask
and emits progress events.
"""


import random
from pathlib import Path
from typing import Callable, Optional

from ..core.config import RFdiffusionConfig
from ..core.events import PipelineEvent, stage_completed, stage_started
from ..core.types import Backbone, DesignTask
from ..tools.rfdiffusion import RFdiffusionWrapper


class BackboneAgent:
    """Agent responsible for protein backbone generation via RFdiffusion.

    This is a pure execution agent — no LLM is involved. It translates a
    structured DesignTask into RFdiffusion commands and returns Backbone
    objects.

    Usage:
        agent = BackboneAgent()
        backbones = agent.execute(task, config, output_dir=Path("./output"))
    """

    def __init__(self, wrapper: Optional[RFdiffusionWrapper] = None):
        self.wrapper = wrapper or RFdiffusionWrapper()

    def execute(
        self,
        task: DesignTask,
        config: RFdiffusionConfig,
        output_dir: Optional[Path] = None,
        dry_run: bool = False,
        use_gpu: bool = True,
        on_event: Optional[Callable[[PipelineEvent], None]] = None,
    ) -> list[Backbone]:
        """Execute backbone generation.

        Args:
            task: Structured design task specification.
            config: RFdiffusion configuration.
            output_dir: Output directory (auto-created if omitted).
            dry_run: If True, generate synthetic backbones (no GPU needed).
            use_gpu: Whether to request GPU execution.
            on_event: Optional callback for progress events.

        Returns:
            List of Backbone objects representing generated structures.
        """
        output_dir = output_dir or Path("./design_output/backbones")
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        n_designs = config.num_designs or task.num_designs

        if on_event:
            on_event(stage_started(
                "backbone",
                f"Generating {n_designs} backbones (dry_run={dry_run})"
            ))

        if dry_run or not self.wrapper.check_available(config.rfdiffusion_dir):
            backbones = self.wrapper.run_dry(task, config, output_dir, use_gpu)
        else:
            backbones = self.wrapper.run(task, config, output_dir, use_gpu)

        if on_event:
            on_event(stage_completed("backbone", len(backbones)))

        return backbones

    @staticmethod
    def check_tool_available(install_dir: str = "") -> bool:
        """Check if RFdiffusion is installed and accessible."""
        return RFdiffusionWrapper.check_available(install_dir)

    @staticmethod
    def build_contig(
        length_range: tuple[int, int],
        design_type: str = "monomer",
        target_chain: str = "A",
        binder_region: str = "10-25",
    ) -> str:
        """Build an RFdiffusion contig string from parameters.

        Examples:
            >>> BackboneAgent.build_contig((50, 200))
            '(50-200)'
            >>> BackboneAgent.build_contig((60, 80), 'binder')
            '[B1-70/0 10-25]'
        """
        lo, hi = length_range
        length = random.randint(lo, hi)

        if design_type == "binder":
            return f"[B1-{length}/0 {binder_region}]"
        elif design_type == "enzyme":
            return f"[B1-{length}/0 5-20]"
        else:
            return f"({length}-{length})"
