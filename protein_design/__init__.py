from __future__ import annotations
"""Protein Design Agent — AI-driven computational protein design.

Based on David Baker Lab's standardized workflow:
  RFdiffusion → ProteinMPNN → AlphaFold → Screening

Architecture:
  - GenericAgent-compatible handler (handlers/)
  - GA-style memory system with L0-L3 SOPs (memory/)
  - Domain agents for each pipeline stage (agents/)
  - Python SDK and Click CLI for programmatic use

Quick start:
  >>> from protein_design import ProteinDesignSDK
  >>> sdk = ProteinDesignSDK()
  >>> result = sdk.design.monomer(num_designs=10, dry_run=True)
  >>> print(result.report)
"""

from .core.config import DesignConfig
from .core.constants import DesignType
from .core.types import (
    Backbone,
    CompositeScore,
    DesignTask,
    PipelineResult,
    SequenceDesign,
    ValidationResult,
)
from .sdk import ProteinDesignSDK

__version__ = "0.1.0"
__all__ = [
    "ProteinDesignSDK",
    "DesignConfig",
    "DesignType",
    "DesignTask",
    "Backbone",
    "SequenceDesign",
    "ValidationResult",
    "CompositeScore",
    "PipelineResult",
]
