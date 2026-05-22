from __future__ import annotations
"""Sequence utilities: FASTA I/O, validation, and amino acid property analysis."""

from pathlib import Path

from ..core.constants import STANDARD_AA_CODES
from ..core.exceptions import SequenceError


# Kyte-Doolittle hydrophobicity scale
HYDROPHOBICITY: dict[str, float] = {
    "A": 1.8, "C": 2.5, "D": -3.5, "E": -3.5, "F": 2.8,
    "G": -0.4, "H": -3.2, "I": 4.5, "K": -3.9, "L": 3.8,
    "M": 1.9, "N": -3.5, "P": -1.6, "Q": -3.5, "R": -4.5,
    "S": -0.8, "T": -0.7, "V": 4.2, "W": -0.9, "Y": -1.3,
}

# Amino acid charges at pH 7.0
CHARGE_PH7: dict[str, float] = {
    "D": -1.0, "E": -1.0, "K": 1.0, "R": 1.0, "H": 0.1,
}

# Molecular weights (Da)
MOLECULAR_WEIGHT: dict[str, float] = {
    "A": 89.09, "C": 121.16, "D": 133.10, "E": 147.13, "F": 165.19,
    "G": 75.07, "H": 155.16, "I": 131.17, "K": 146.19, "L": 131.17,
    "M": 149.21, "N": 132.12, "P": 115.13, "Q": 146.15, "R": 174.20,
    "S": 105.09, "T": 119.12, "V": 117.15, "W": 204.23, "Y": 181.19,
}


# ---------------------------------------------------------------------------
# FASTA I/O
# ---------------------------------------------------------------------------

def read_fasta(path: Path) -> dict[str, str]:
    """Read a FASTA file and return {header: sequence} dict."""
    sequences: dict[str, str] = {}
    current_header = ""
    current_parts: list[str] = []

    with open(path, "r") as fh:
        for line in fh:
            line = line.strip()
            if line.startswith(">"):
                if current_header:
                    sequences[current_header] = "".join(current_parts)
                current_header = line[1:]
                current_parts = []
            elif line:
                current_parts.append(line)

    if current_header:
        sequences[current_header] = "".join(current_parts)

    return sequences


def write_fasta(path: Path, sequences: dict[str, str]) -> None:
    """Write sequences to a FASTA file."""
    with open(path, "w") as fh:
        for header, seq in sequences.items():
            fh.write(f">{header}\n")
            for i in range(0, len(seq), 60):
                fh.write(seq[i:i+60] + "\n")


def write_single_fasta(path: Path, header: str, sequence: str) -> None:
    """Write a single sequence to a FASTA file."""
    write_fasta(path, {header: sequence})


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_sequence(seq: str) -> bool:
    """Check that a sequence contains only valid amino acid codes."""
    return all(aa in STANDARD_AA_CODES for aa in seq)


def validate_sequence_raise(seq: str) -> None:
    """Validate and raise SequenceError if invalid."""
    for i, aa in enumerate(seq):
        if aa not in STANDARD_AA_CODES:
            raise SequenceError(
                f"Invalid amino acid '{aa}' at position {i+1} in sequence"
            )


# ---------------------------------------------------------------------------
# Property analysis
# ---------------------------------------------------------------------------

def compute_hydrophobicity(seq: str) -> list[float]:
    """Compute per-residue Kyte-Doolittle hydrophobicity."""
    return [HYDROPHOBICITY.get(aa, 0.0) for aa in seq]


def mean_hydrophobicity(seq: str) -> float:
    """Compute mean hydrophobicity of a sequence."""
    values = compute_hydrophobicity(seq)
    return sum(values) / len(values) if values else 0.0


def compute_charge(seq: str, pH: float = 7.0) -> float:
    """Compute net charge of a sequence at given pH.

    Currently uses fixed charge at pH 7.0 as a reasonable default.
    For pH-dependent calculations use a proper pKa-based model.
    """
    charge = 0.0
    for aa in seq:
        charge += CHARGE_PH7.get(aa, 0.0)
    # N-terminus (+1) and C-terminus (-1) roughly cancel at pH 7
    return charge


def compute_molecular_weight(seq: str) -> float:
    """Compute molecular weight in Daltons."""
    # Subtract water for each peptide bond (n-1 water molecules)
    water_mass = 18.015
    total = sum(MOLECULAR_WEIGHT.get(aa, 110.0) for aa in seq)
    return total - water_mass * (len(seq) - 1) if len(seq) > 0 else 0.0


def compute_sequence_identity(seq1: str, seq2: str) -> float:
    """Compute sequence identity between two aligned sequences."""
    if len(seq1) != len(seq2):
        min_len = min(len(seq1), len(seq2))
        seq1, seq2 = seq1[:min_len], seq2[:min_len]
    if not seq1:
        return 0.0
    matches = sum(1 for a, b in zip(seq1, seq2) if a == b)
    return matches / len(seq1)


def amino_acid_composition(seq: str) -> dict[str, float]:
    """Compute amino acid composition (fraction of each residue type)."""
    if not seq:
        return {}
    counts: dict[str, int] = {}
    for aa in seq:
        counts[aa] = counts.get(aa, 0) + 1
    return {aa: count / len(seq) for aa, count in sorted(counts.items())}


def predict_solubility(seq: str) -> float:
    """Heuristic solubility prediction based on hydrophobicity and charge.

    Returns a score from 0 (insoluble) to 1 (highly soluble).
    This is a simplified proxy — for accurate predictions use CamSol or SoluProt.
    """
    if not seq:
        return 0.5

    # High mean hydrophobicity → insoluble
    hydro = mean_hydrophobicity(seq)
    # Net charge away from zero → more soluble
    charge = abs(compute_charge(seq))
    # Penalize very long hydrophobic stretches
    max_hydro_stretch = 0
    current_stretch = 0
    for aa in seq:
        if HYDROPHOBICITY.get(aa, 0) > 1.0:
            current_stretch += 1
            max_hydro_stretch = max(max_hydro_stretch, current_stretch)
        else:
            current_stretch = 0

    # Simple linear combination
    score = 0.6 - 0.05 * max(0, hydro) + 0.05 * charge - 0.05 * max(0, max_hydro_stretch - 5)
    return max(0.0, min(1.0, score))
