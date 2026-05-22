from __future__ import annotations
"""Pipeline state management and checkpointing.

Enables long-running design pipelines to be paused and resumed.
State is serialized as JSON with file path references to intermediate artifacts.
"""


import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from ..core.constants import StageStatus
from ..core.types import DesignTask


@dataclass
class PipelineState:
    """Serializable snapshot of pipeline progress.

    Saved after each stage completes. Can be used to resume a failed or
    interrupted pipeline run from the last completed stage.
    """
    task: Optional[DesignTask] = None
    config_hash: str = ""
    current_stage: str = ""
    stage_statuses: dict[str, str] = field(default_factory=dict)
    artifacts: dict[str, list[str]] = field(default_factory=dict)
    completed_backbones: int = 0
    completed_sequences: int = 0
    completed_validations: int = 0
    passed_designs: int = 0
    iteration: int = 0
    timestamp: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not self.timestamp:
            self.timestamp = datetime.now().isoformat()

    # ------------------------------------------------------------------
    # Serialization
    # ------------------------------------------------------------------

    def save(self, path: Path) -> None:
        """Write state to a JSON checkpoint file."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "task": _task_to_dict(self.task) if self.task else None,
            "config_hash": self.config_hash,
            "current_stage": self.current_stage,
            "stage_statuses": self.stage_statuses,
            "artifacts": self.artifacts,
            "completed_backbones": self.completed_backbones,
            "completed_sequences": self.completed_sequences,
            "completed_validations": self.completed_validations,
            "passed_designs": self.passed_designs,
            "iteration": self.iteration,
            "timestamp": self.timestamp,
            "metadata": self.metadata,
        }
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, default=str)

    @classmethod
    def load(cls, path: Path) -> "PipelineState":
        """Load state from a JSON checkpoint file."""
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)

        task = None
        if data.get("task"):
            task = _task_from_dict(data["task"])

        return cls(
            task=task,
            config_hash=data.get("config_hash", ""),
            current_stage=data.get("current_stage", ""),
            stage_statuses=data.get("stage_statuses", {}),
            artifacts=data.get("artifacts", {}),
            completed_backbones=data.get("completed_backbones", 0),
            completed_sequences=data.get("completed_sequences", 0),
            completed_validations=data.get("completed_validations", 0),
            passed_designs=data.get("passed_designs", 0),
            iteration=data.get("iteration", 0),
            timestamp=data.get("timestamp", ""),
            metadata=data.get("metadata", {}),
        )

    # ------------------------------------------------------------------
    # Status helpers
    # ------------------------------------------------------------------

    def update_stage(self, name: str, status: StageStatus) -> None:
        self.stage_statuses[name] = status.value
        self.current_stage = name

    def add_artifacts(self, stage: str, paths: list[str]) -> None:
        self.artifacts[stage] = paths

    def increment_backbones(self, count: int = 1) -> None:
        self.completed_backbones += count

    def increment_sequences(self, count: int = 1) -> None:
        self.completed_sequences += count

    def increment_validations(self, count: int = 1) -> None:
        self.completed_validations += count

    @property
    def progress_summary(self) -> str:
        return (
            f"Iteration {self.iteration}: "
            f"{self.completed_backbones} backbones, "
            f"{self.completed_sequences} sequences, "
            f"{self.completed_validations} validated, "
            f"{self.passed_designs} passed"
        )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _task_to_dict(task: DesignTask) -> dict[str, Any]:
    return {
        "design_type": task.design_type,
        "target_pdb": str(task.target_pdb) if task.target_pdb else None,
        "target_chain": task.target_chain,
        "hotspot_residues": task.hotspot_residues,
        "num_designs": task.num_designs,
        "length_range": list(task.length_range),
        "description": task.description,
    }


def _task_from_dict(data: dict[str, Any]) -> DesignTask:
    from ..core.constants import DesignType
    return DesignTask(
        design_type=DesignType(data.get("design_type", "monomer")),
        target_pdb=Path(data["target_pdb"]) if data.get("target_pdb") else None,
        target_chain=data.get("target_chain"),
        hotspot_residues=data.get("hotspot_residues"),
        num_designs=data.get("num_designs", 100),
        length_range=tuple(data.get("length_range", (50, 200))),
        description=data.get("description", ""),
    )


def compute_config_hash(config: Any) -> str:
    """Compute a stable hash of a DesignConfig for tracking."""
    raw = json.dumps(config, default=str, sort_keys=True)
    return hashlib.md5(raw.encode()).hexdigest()[:12]
