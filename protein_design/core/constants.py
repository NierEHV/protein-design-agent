from __future__ import annotations
"""Enumerations for the protein design agent workflow."""

from enum import Enum


class DesignType(str, Enum):
    """Types of protein design tasks."""
    BINDER = "binder"
    ENZYME = "enzyme"
    MONOMER = "monomer"
    MOTIF_SCAFFOLDING = "motif_scaffolding"
    SYMMETRIC_OLIGOMER = "symmetric_oligomer"


class StageStatus(str, Enum):
    """Status of a pipeline stage during execution."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class ToolStatus(str, Enum):
    """Availability status of an external tool."""
    AVAILABLE = "available"
    NOT_FOUND = "not_found"
    ERROR = "error"
    DRY_RUN = "dry_run"


class EventType(str, Enum):
    """Types of pipeline events emitted during execution."""
    PIPELINE_STARTED = "pipeline_started"
    PIPELINE_COMPLETED = "pipeline_completed"
    STAGE_STARTED = "stage_started"
    STAGE_COMPLETED = "stage_completed"
    STAGE_FAILED = "stage_failed"
    PROGRESS = "progress"
    LOOPBACK_TRIGGERED = "loopback_triggered"
    DESIGN_PASSED = "design_passed"
    DESIGN_REJECTED = "design_rejected"


class ScoringMetric(str, Enum):
    """Metrics used for composite scoring of designs."""
    PLDDT = "plddt"
    RMSD = "rmsd"
    I_PTM = "i_ptm"
    PAE = "pae"
    MPNN_SCORE = "mpnn_score"
    TM_SCORE = "tm_score"
    SOLUBILITY = "solubility"
    AGGREGATION = "aggregation"
    STABILITY = "stability"
    IMMUNOGENICITY = "immunogenicity"


# Default score weights for different design types
DEFAULT_SCORE_WEIGHTS: dict[str, dict[str, float]] = {
    DesignType.BINDER: {
        ScoringMetric.PLDDT: 0.25,
        ScoringMetric.RMSD: 0.15,
        ScoringMetric.I_PTM: 0.25,
        ScoringMetric.MPNN_SCORE: 0.10,
        ScoringMetric.PAE: 0.10,
        ScoringMetric.SOLUBILITY: 0.05,
        ScoringMetric.AGGREGATION: 0.05,
        ScoringMetric.STABILITY: 0.05,
    },
    DesignType.ENZYME: {
        ScoringMetric.PLDDT: 0.30,
        ScoringMetric.RMSD: 0.25,
        ScoringMetric.MPNN_SCORE: 0.15,
        ScoringMetric.PAE: 0.10,
        ScoringMetric.SOLUBILITY: 0.05,
        ScoringMetric.STABILITY: 0.10,
        ScoringMetric.IMMUNOGENICITY: 0.05,
    },
    DesignType.MONOMER: {
        ScoringMetric.PLDDT: 0.45,
        ScoringMetric.RMSD: 0.25,
        ScoringMetric.MPNN_SCORE: 0.10,
        ScoringMetric.PAE: 0.05,
        ScoringMetric.SOLUBILITY: 0.05,
        ScoringMetric.AGGREGATION: 0.05,
        ScoringMetric.STABILITY: 0.05,
    },
    DesignType.MOTIF_SCAFFOLDING: {
        ScoringMetric.PLDDT: 0.30,
        ScoringMetric.RMSD: 0.30,
        ScoringMetric.MPNN_SCORE: 0.15,
        ScoringMetric.PAE: 0.10,
        ScoringMetric.SOLUBILITY: 0.05,
        ScoringMetric.AGGREGATION: 0.05,
        ScoringMetric.STABILITY: 0.05,
    },
    DesignType.SYMMETRIC_OLIGOMER: {
        ScoringMetric.PLDDT: 0.35,
        ScoringMetric.RMSD: 0.20,
        ScoringMetric.MPNN_SCORE: 0.20,
        ScoringMetric.PAE: 0.10,
        ScoringMetric.SOLUBILITY: 0.05,
        ScoringMetric.AGGREGATION: 0.05,
        ScoringMetric.STABILITY: 0.05,
    },
}

# Standard amino acid 1-letter codes
STANDARD_AA_CODES: set[str] = set("ACDEFGHIKLMNPQRSTVWY")

# Screening thresholds
DEFAULT_MIN_PLDDT = 80.0
DEFAULT_MAX_RMSD = 2.0
DEFAULT_MIN_I_PTM = 0.5
DEFAULT_MAX_PAE = 10.0
DEFAULT_MIN_DESIGNS_TO_PASS = 5
DEFAULT_TOP_N = 10
DEFAULT_MAX_ITERATIONS = 3
