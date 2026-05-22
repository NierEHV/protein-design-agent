from __future__ import annotations
"""Domain types for the protein design agent workflow.

All domain concepts are expressed as frozen dataclasses for immutability
and deterministic hash-based identity.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from .constants import DesignType

if TYPE_CHECKING:
    from ..tools.biophysical import BiophysicalProperties


# ---------------------------------------------------------------------------
# Input specification
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DesignTask:
    """The user's design intent, parsed by the Orchestrator.

    This is the structured representation of a natural language design request.
    The Orchestrator's LLM (or CLI parser) populates this from user input.
    """
    design_type: DesignType
    target_pdb: Optional[Path] = None
    target_chain: Optional[str] = None
    hotspot_residues: Optional[list[str]] = None       # e.g. ["A:12", "A:45"]
    motif_pdb: Optional[Path] = None
    symmetry: Optional[str] = None                      # e.g. "C3", "D2"
    num_designs: int = 100
    length_range: tuple[int, int] = (50, 200)
    ligand_smiles: Optional[str] = None
    contig_override: Optional[str] = None               # raw RFdiffusion contig
    description: str = ""


# ---------------------------------------------------------------------------
# Intermediate outputs
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Backbone:
    """A generated protein backbone (output of RFdiffusion)."""
    pdb_path: Path
    design_id: str
    generation_params: dict = field(default_factory=dict)


@dataclass(frozen=True)
class SequenceDesign:
    """A sequence designed onto a backbone (output of ProteinMPNN)."""
    backbone: Backbone
    sequence: str                                       # 1-letter amino acid codes
    fasta_path: Path
    mpnn_score: float
    temperature: float
    seq_index: int                                      # variant index for this backbone


@dataclass(frozen=True)
class ValidationResult:
    """Structure prediction validation (output of AlphaFold)."""
    sequence_design: SequenceDesign
    predicted_pdb: Path
    plddt: float                                        # mean pLDDT
    plddt_per_residue: list[float] = field(default_factory=list)
    rmsd: float = float("inf")
    i_ptm: float = 0.0
    pae: float = float("inf")
    pae_matrix_path: Optional[Path] = None
    tm_score: float = 0.0
    status: str = "pending"                             # "success" | "low_confidence" | "failed"


# ---------------------------------------------------------------------------
# Pipeline output
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CompositeScore:
    """A ranked design with composite quality score."""
    sequence_design: SequenceDesign
    validation: ValidationResult
    total_score: float
    component_scores: dict[str, float] = field(default_factory=dict)
    rank: int = 0
    biophysical: Optional["BiophysicalProperties"] = None


@dataclass
class PipelineResult:
    """Aggregate result of a full pipeline run."""
    task: DesignTask
    passed_designs: list[CompositeScore]
    all_designs: list[CompositeScore]
    total_backbones: int
    total_sequences: int
    total_validated: int
    iterations: int
    elapsed_seconds: float
    report: str = ""
