from __future__ import annotations
"""Pre-built pipeline stage factory functions.

Each factory returns a callable suitable for Pipeline.add_stage(func=...).
This keeps the pipeline assembly declarative and testable.
"""


from pathlib import Path
from typing import Any, Callable

from ..agents.backbone_agent import BackboneAgent
from ..agents.screening_agent import ScreeningAgent
from ..agents.sequence_agent import SequenceAgent
from ..agents.validation_agent import ValidationAgent
from ..core.config import AlphaFoldConfig, ProteinMPNNConfig, RFdiffusionConfig, ScreeningConfig


def make_backbone_stage(
    agent: BackboneAgent,
    config: RFdiffusionConfig,
    dry_run: bool = False,
) -> Callable[..., Any]:
    """Factory: returns a callable that runs backbone generation."""
    def run(context: dict, **kwargs: Any) -> Any:
        task = context.get("task")
        if task is None:
            raise ValueError("context missing 'task' for backbone stage")
        use_gpu = context.get("use_gpu", False)
        output_dir = context.get("output_dir")
        if output_dir:
            output_dir = Path(output_dir) / "backbones"
        return agent.execute(task, config, output_dir=output_dir, dry_run=dry_run, use_gpu=use_gpu)
    return run


def make_sequence_stage(
    agent: SequenceAgent,
    config: ProteinMPNNConfig,
    dry_run: bool = False,
) -> Callable[..., Any]:
    """Factory: returns a callable that runs sequence design."""
    def run(context: dict, **kwargs: Any) -> Any:
        backbones = context.get("backbone_result")
        if backbones is None:
            raise ValueError("context missing 'backbone_result' for sequence stage")
        use_gpu = context.get("use_gpu", False)
        output_dir = context.get("output_dir")
        if output_dir:
            output_dir = Path(output_dir) / "sequences"
        return agent.execute(backbones, config, output_dir=output_dir, dry_run=dry_run, use_gpu=use_gpu)
    return run


def make_validation_stage(
    agent: ValidationAgent,
    config: AlphaFoldConfig,
    dry_run: bool = False,
) -> Callable[..., Any]:
    """Factory: returns a callable that runs structure validation."""
    def run(context: dict, **kwargs: Any) -> Any:
        sequences = context.get("sequence_result")
        if sequences is None:
            raise ValueError("context missing 'sequence_result' for validation stage")
        use_gpu = context.get("use_gpu", False)
        output_dir = context.get("output_dir")
        if output_dir:
            output_dir = Path(output_dir) / "validation"
        return agent.execute(sequences, config, output_dir=output_dir, dry_run=dry_run, use_gpu=use_gpu)
    return run


def make_screening_stage(
    agent: ScreeningAgent,
    config: ScreeningConfig,
) -> Callable[..., Any]:
    """Factory: returns a callable that runs screening and ranking."""
    def run(context: dict, **kwargs: Any) -> Any:
        validations = context.get("validation_result")
        if validations is None:
            raise ValueError("context missing 'validation_result' for screening stage")
        passed, rejected = agent.execute(validations, config)
        context["screening_passed"] = len(passed)
        context["screening_rejected"] = len(rejected)
        context["screening_all"] = passed + rejected
        return passed
    return run


def make_loopback_rule(
    min_designs: int = 5,
    max_iterations: int = 3,
) -> Any:
    """Factory: returns a LoopbackRule for the design-test-learn cycle."""
    from .engine import LoopbackRule

    return LoopbackRule(
        condition=lambda ctx: ctx.get("screening_passed", 0) < min_designs,
        target_stage="backbone",
        max_iterations=max_iterations,
        description=f"Fewer than {min_designs} designs passed screening",
    )
