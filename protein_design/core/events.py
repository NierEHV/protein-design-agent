from __future__ import annotations
"""Pipeline event system for progress reporting.

Events flow through the pipeline via an `on_event` callback,
enabling real-time progress display in CLI, SDK, or UI consumers.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from .constants import EventType


@dataclass
class PipelineEvent:
    """Emitted at key moments during pipeline execution."""
    event_type: EventType
    stage_name: str = ""
    message: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: str = ""

    def __post_init__(self):
        if not self.timestamp:
            self.timestamp = datetime.now().isoformat()


# Convenience constructors

def pipeline_started(task_desc: str) -> PipelineEvent:
    return PipelineEvent(
        event_type=EventType.PIPELINE_STARTED,
        message=f"Pipeline started: {task_desc}",
    )


def pipeline_completed(passed: int, total: int, elapsed: float) -> PipelineEvent:
    return PipelineEvent(
        event_type=EventType.PIPELINE_COMPLETED,
        message=f"Pipeline complete: {passed}/{total} designs passed in {elapsed:.1f}s",
        payload={"passed": passed, "total": total, "elapsed": elapsed},
    )


def stage_started(stage: str, detail: str = "") -> PipelineEvent:
    return PipelineEvent(
        event_type=EventType.STAGE_STARTED,
        stage_name=stage,
        message=f"[{stage}] Starting: {detail}" if detail else f"[{stage}] Starting",
    )


def stage_completed(stage: str, count: int, detail: str = "") -> PipelineEvent:
    return PipelineEvent(
        event_type=EventType.STAGE_COMPLETED,
        stage_name=stage,
        message=f"[{stage}] Completed: {count} items" + (f" ({detail})" if detail else ""),
        payload={"count": count},
    )


def stage_failed(stage: str, error: str) -> PipelineEvent:
    return PipelineEvent(
        event_type=EventType.STAGE_FAILED,
        stage_name=stage,
        message=f"[{stage}] FAILED: {error}",
        payload={"error": error},
    )


def progress_update(stage: str, current: int, total: int, message: str = "") -> PipelineEvent:
    return PipelineEvent(
        event_type=EventType.PROGRESS,
        stage_name=stage,
        message=message or f"[{stage}] {current}/{total}",
        payload={"current": current, "total": total},
    )


def loopback_triggered(reason: str, iteration: int) -> PipelineEvent:
    return PipelineEvent(
        event_type=EventType.LOOPBACK_TRIGGERED,
        message=f"Loopback triggered (iteration {iteration}): {reason}",
        payload={"reason": reason, "iteration": iteration},
    )


def design_passed(design_id: str, score: float) -> PipelineEvent:
    return PipelineEvent(
        event_type=EventType.DESIGN_PASSED,
        message=f"Design {design_id} passed screening (score: {score:.3f})",
        payload={"design_id": design_id, "score": score},
    )
