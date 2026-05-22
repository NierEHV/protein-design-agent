from __future__ import annotations
"""Exception hierarchy for the protein design agent workflow.

Follows a 2-level pattern: broad category -> specific subtype.
Each exception carries an exit_code for CLI translation.
"""


class ProteinDesignError(Exception):
    """Base exception for all protein design errors."""
    exit_code: int = 1


class ConfigError(ProteinDesignError):
    """Configuration-related errors (missing file, invalid YAML, bad value)."""
    exit_code = 2


class ToolNotFoundError(ProteinDesignError):
    """A required external tool (RFdiffusion, ProteinMPNN, AlphaFold) is not installed."""
    exit_code = 3


class ToolExecutionError(ProteinDesignError):
    """An external tool failed during execution."""
    exit_code = 4


class GPUError(ProteinDesignError):
    """GPU-related errors."""
    exit_code = 5


class GPUNotAvailableError(GPUError):
    """No compatible GPU detected."""
    pass


class GPUOutOfMemoryError(GPUError):
    """GPU out of memory during execution."""
    pass


class PipelineError(ProteinDesignError):
    """Pipeline execution errors."""
    exit_code = 6


class PipelineStageError(PipelineError):
    """A specific pipeline stage failed."""
    pass


class PipelineCycleError(PipelineError):
    """A cycle was detected in the pipeline DAG."""
    pass


class ValidationError(ProteinDesignError):
    """A design failed quality validation (low pLDDT, high RMSD, etc.)."""
    exit_code = 7


class DesignRejectedError(ValidationError):
    """A design was rejected during screening (below thresholds)."""
    pass


class PDBSyntaxError(ProteinDesignError):
    """Invalid or unparseable PDB file."""
    exit_code = 8


class SequenceError(ProteinDesignError):
    """Invalid amino acid sequence."""
    exit_code = 9
