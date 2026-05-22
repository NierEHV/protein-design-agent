from __future__ import annotations
"""DAG pipeline engine for protein design workflows.

Adapted from the omics-platform pipeline engine. Supports:
- Fluent stage registration with dependency declarations
- Kahn's algorithm topological sort with cycle detection
- Stage status tracking (PENDING → RUNNING → COMPLETED/FAILED/SKIPPED)
- GPU dispatch hints
- Loopback rules for design-test-learn feedback cycles
- JSON checkpoint save/restore
"""


import json
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from ..core.constants import StageStatus
from ..core.events import (
    PipelineEvent,
    stage_completed,
    stage_failed,
    stage_started,
)
from ..core.exceptions import PipelineCycleError, PipelineStageError


# ---------------------------------------------------------------------------
# Pipeline stage
# ---------------------------------------------------------------------------

@dataclass
class PipelineStage:
    """A single stage in the pipeline DAG.

    Each stage wraps a callable (typically an agent's execute method) and
    declares its upstream dependencies. The pipeline engine resolves the
    execution order via topological sort.
    """
    name: str
    func: Callable[..., Any]
    depends_on: list[str] = field(default_factory=list)
    gpu_required: bool = False
    gpu_beneficial: bool = False
    skip_if: Optional[Callable[[dict], bool]] = None
    status: StageStatus = StageStatus.PENDING
    error_message: str = ""
    started_at: float = 0.0
    completed_at: float = 0.0

    def run(self, context: dict, **kwargs: Any) -> Any:
        """Execute the stage, wrapping exceptions."""
        self.status = StageStatus.RUNNING
        self.started_at = time.time()
        try:
            result = self.func(context, **kwargs)
            self.status = StageStatus.COMPLETED
            self.completed_at = time.time()
            return result
        except Exception as exc:
            self.status = StageStatus.FAILED
            self.completed_at = time.time()
            self.error_message = str(exc)
            raise PipelineStageError(
                f"Stage '{self.name}' failed: {exc}"
            ) from exc

    @property
    def elapsed(self) -> float:
        if self.started_at == 0:
            return 0.0
        end = self.completed_at if self.completed_at > 0 else time.time()
        return end - self.started_at


# ---------------------------------------------------------------------------
# Loopback rule
# ---------------------------------------------------------------------------

@dataclass
class LoopbackRule:
    """Defines a feedback loop: if condition is met, go back to target stage.

    Used for the design-test-learn cycle: if not enough designs pass screening,
    re-run backbone generation with adjusted parameters.
    """
    condition: Callable[[dict], bool]
    target_stage: str
    max_iterations: int = 3
    param_adjustment: Optional[Callable[[dict], dict]] = None
    description: str = ""


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

@dataclass
class Pipeline:
    """DAG pipeline for orchestrating protein design stages.

    Usage:
        pipeline = Pipeline(name="binder_design")
        pipeline.add_stage("backbone", backbone_agent.execute, depends_on=[],
                          gpu_beneficial=True)
        pipeline.add_stage("sequence", sequence_agent.execute, depends_on=["backbone"])
        pipeline.resolve()
        pipeline.run(context={"task": task})

        # With loopback:
        pipeline.add_loopback(LoopbackRule(
            condition=lambda ctx: ctx.get("passed", 0) < 5,
            target_stage="backbone",
            max_iterations=3,
        ))
    """

    name: str = ""
    stages: dict[str, PipelineStage] = field(default_factory=dict)
    _execution_order: list[str] = field(default_factory=list)
    _context: dict = field(default_factory=dict)
    _loopback_rules: list[LoopbackRule] = field(default_factory=list)
    _current_iteration: int = 0

    # ------------------------------------------------------------------
    # Building API (fluent)
    # ------------------------------------------------------------------

    def add_stage(
        self,
        name: str,
        func: Callable[..., Any],
        depends_on: Optional[list[str]] = None,
        gpu_required: bool = False,
        gpu_beneficial: bool = False,
        skip_if: Optional[Callable[[dict], bool]] = None,
    ) -> "Pipeline":
        """Register a stage. Returns self for fluent chaining."""
        self.stages[name] = PipelineStage(
            name=name,
            func=func,
            depends_on=depends_on or [],
            gpu_required=gpu_required,
            gpu_beneficial=gpu_beneficial,
            skip_if=skip_if,
        )
        return self

    def add_loopback(self, rule: LoopbackRule) -> "Pipeline":
        """Register a feedback loopback rule."""
        self._loopback_rules.append(rule)
        return self

    # ------------------------------------------------------------------
    # Resolution
    # ------------------------------------------------------------------

    def resolve(self) -> list[str]:
        """Topological sort (Kahn's algorithm) with cycle detection.

        Returns the execution order. Caches the result until stages change.
        """
        if self._execution_order:
            return self._execution_order

        in_degree: dict[str, int] = {name: len(s.depends_on) for name, s in self.stages.items()}
        adj: dict[str, list[str]] = {name: [] for name in self.stages}

        for name, stage in self.stages.items():
            for dep in stage.depends_on:
                if dep not in adj:
                    raise PipelineCycleError(
                        f"Stage '{name}' depends on unknown stage '{dep}'"
                    )
                adj[dep].append(name)

        queue: deque[str] = deque(n for n, d in in_degree.items() if d == 0)
        order: list[str] = []

        while queue:
            node = queue.popleft()
            order.append(node)
            for neighbor in adj.get(node, []):
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

        if len(order) != len(self.stages):
            remaining = set(self.stages) - set(order)
            raise PipelineCycleError(
                f"Cycle detected in pipeline DAG. Unresolved stages: {remaining}"
            )

        self._execution_order = order
        return order

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------

    def run(
        self,
        context: Optional[dict] = None,
        use_gpu: bool = False,
        on_event: Optional[Callable[[PipelineEvent], None]] = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Execute all stages in topological order.

        Returns the context dict with stage outputs stored under
        context["<stage_name>_result"].
        """
        self._context = context or {}
        self._context["use_gpu"] = use_gpu
        self.reset()
        order = self.resolve()

        for stage_name in order:
            stage = self.stages[stage_name]

            # Check skip condition
            if stage.skip_if and stage.skip_if(self._context):
                stage.status = StageStatus.SKIPPED
                continue

            # Emit start event
            if on_event:
                on_event(stage_started(stage_name))

            # Execute
            try:
                result = stage.run(self._context, **kwargs)
                self._context[f"{stage_name}_result"] = result
                if on_event:
                    count = _result_count(result)
                    on_event(stage_completed(stage_name, count))
            except PipelineStageError:
                if on_event:
                    on_event(stage_failed(stage_name, stage.error_message))
                raise

        # Check loopback rules
        triggered_rule = self._check_loopback()
        if triggered_rule:
            self._current_iteration += 1
            if self._current_iteration < triggered_rule.max_iterations:
                if triggered_rule.param_adjustment:
                    adjustment = triggered_rule.param_adjustment(self._context)
                    self._context.update(adjustment)
                # Re-run from the target stage
                return self._run_loopback(
                    triggered_rule, use_gpu=use_gpu, on_event=on_event, **kwargs
                )

        return self._context

    def _run_loopback(
        self,
        rule: LoopbackRule,
        use_gpu: bool = False,
        on_event: Optional[Callable[[PipelineEvent], None]] = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Re-execute from the target stage onwards."""
        from ..core.events import loopback_triggered as lt

        if on_event:
            on_event(lt(rule.description, self._current_iteration))

        order = self.resolve()
        try:
            target_idx = order.index(rule.target_stage)
        except ValueError:
            return self._context

        for stage_name in order[target_idx:]:
            stage = self.stages[stage_name]
            stage.status = StageStatus.PENDING
            if stage.skip_if and stage.skip_if(self._context):
                stage.status = StageStatus.SKIPPED
                continue
            if on_event:
                on_event(stage_started(stage_name))
            try:
                result = stage.run(self._context, **kwargs)
                self._context[f"{stage_name}_result"] = result
                if on_event:
                    on_event(stage_completed(stage_name, _result_count(result)))
            except PipelineStageError:
                if on_event:
                    on_event(stage_failed(stage_name, stage.error_message))
                raise

        return self._context

    # ------------------------------------------------------------------
    # Checkpointing
    # ------------------------------------------------------------------

    def save_checkpoint(self, path: Path) -> None:
        """Save pipeline state as JSON for later resume."""
        state = {
            "name": self.name,
            "stages": {
                name: {
                    "status": s.status.value,
                    "depends_on": s.depends_on,
                    "started_at": s.started_at,
                    "completed_at": s.completed_at,
                    "error_message": s.error_message,
                }
                for name, s in self.stages.items()
            },
            "execution_order": self._execution_order,
            "current_iteration": self._current_iteration,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2)

    def load_checkpoint(self, path: Path) -> dict[str, Any]:
        """Load pipeline state from a checkpoint file."""
        with open(path, "r", encoding="utf-8") as fh:
            state = json.load(fh)
        self.name = state.get("name", self.name)
        self._execution_order = state.get("execution_order", [])
        self._current_iteration = state.get("current_iteration", 0)
        for name, sd in state.get("stages", {}).items():
            if name in self.stages:
                self.stages[name].status = StageStatus(sd["status"])
                self.stages[name].started_at = sd.get("started_at", 0)
                self.stages[name].completed_at = sd.get("completed_at", 0)
                self.stages[name].error_message = sd.get("error_message", "")
        return state

    # ------------------------------------------------------------------
    # Utilities
    # ------------------------------------------------------------------

    def reset(self) -> None:
        """Reset all stages to PENDING."""
        for stage in self.stages.values():
            stage.status = StageStatus.PENDING
            stage.error_message = ""
            stage.started_at = 0.0
            stage.completed_at = 0.0

    def summary(self) -> str:
        """Human-readable pipeline DAG summary."""
        lines = [f"Pipeline: {self.name or '(unnamed)'}"]
        lines.append(f"Iteration: {self._current_iteration}")
        lines.append("-" * 50)
        order = self._execution_order or list(self.stages.keys())
        for name in order:
            stage = self.stages[name]
            status_mark = _status_icon(stage.status)
            gpu_tag = " [GPU]" if stage.gpu_required else (
                " [gpu+]" if stage.gpu_beneficial else ""
            )
            deps = f"  ← {', '.join(stage.depends_on)}" if stage.depends_on else ""
            elapsed = f" ({stage.elapsed:.1f}s)" if stage.elapsed > 0 else ""
            lines.append(
                f"  {status_mark} {name}{gpu_tag}{deps}{elapsed}"
            )
            if stage.error_message:
                lines.append(f"      Error: {stage.error_message}")
        return "\n".join(lines)

    def _check_loopback(self) -> Optional[LoopbackRule]:
        """Check if any loopback rule's condition is met."""
        for rule in self._loopback_rules:
            try:
                if rule.condition(self._context):
                    return rule
            except Exception:
                pass
        return None


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _status_icon(status: StageStatus) -> str:
    mapping = {
        StageStatus.PENDING: "○",
        StageStatus.RUNNING: "◐",
        StageStatus.COMPLETED: "●",
        StageStatus.FAILED: "✕",
        StageStatus.SKIPPED: "◌",
    }
    return mapping.get(status, "?")


def _result_count(result: Any) -> int:
    """Extract item count from a result for event reporting."""
    if isinstance(result, list):
        return len(result)
    if hasattr(result, "__len__") and not isinstance(result, (str, bytes)):
        return len(result)
    return 1
