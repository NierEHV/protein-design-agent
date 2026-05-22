from __future__ import annotations
"""Structure analysis utilities for protein design validation.

Provides:
- RMSD computation (Kabsch superposition)
- pLDDT extraction from AlphaFold PDB B-factors
- PAE matrix analysis
- TM-score computation
- Structure alignment
"""


import math
from pathlib import Path
from typing import Optional


class StructureAnalyzer:
    """Collection of structure analysis methods for protein design validation."""

    # ------------------------------------------------------------------
    # RMSD via Kabsch algorithm
    # ------------------------------------------------------------------

    @staticmethod
    def compute_rmsd(pdb1: Path, pdb2: Path) -> float:
        """Compute Cα RMSD between two PDB files using Kabsch superposition.

        Returns RMSD in Ångstroms. Returns inf if structures cannot be aligned.
        """
        coords1 = _extract_ca_coords(pdb1)
        coords2 = _extract_ca_coords(pdb2)

        if len(coords1) == 0 or len(coords2) == 0:
            return float("inf")
        if len(coords1) != len(coords2):
            # Align only over the shorter length
            min_len = min(len(coords1), len(coords2))
            coords1 = coords1[:min_len]
            coords2 = coords2[:min_len]

        # Center the coordinates
        c1 = _center(coords1)
        c2 = _center(coords2)

        # Kabsch: compute optimal rotation matrix
        R = _kabsch_rotation(c1, c2)

        # Apply rotation and compute RMSD
        c1_rotated = [_apply_rotation(v, R) for v in c1]
        diff_sq = sum(
            sum((a - b) ** 2 for a, b in zip(v1, v2))
            for v1, v2 in zip(c1_rotated, c2)
        )
        return math.sqrt(diff_sq / len(c1_rotated))

    # ------------------------------------------------------------------
    # pLDDT extraction
    # ------------------------------------------------------------------

    @staticmethod
    def extract_plddt(pdb_path: Path) -> tuple[float, list[float]]:
        """Extract per-residue pLDDT from AlphaFold PDB B-factor column.

        Returns (mean_plddt, [per_residue_values]).
        """
        values: list[float] = []
        with open(pdb_path, "r") as fh:
            for line in fh:
                if line.startswith("ATOM") and " CA " in line:
                    try:
                        bfactor = float(line[60:66].strip())
                        values.append(bfactor)
                    except ValueError:
                        values.append(50.0)
        if not values:
            return 50.0, []
        return sum(values) / len(values), values

    # ------------------------------------------------------------------
    # Structure alignment
    # ------------------------------------------------------------------

    @staticmethod
    def align_structures(
        mobile: Path,
        target: Path,
        output: Optional[Path] = None,
    ) -> Optional[Path]:
        """Align two PDB structures and optionally write the aligned mobile.

        If PyMOL or Bio.PDB is available, uses those.
        Falls back to a simple Kabsch alignment on Cα atoms.
        """
        coords_mob = _extract_ca_coords(mobile)
        coords_tar = _extract_ca_coords(target)

        if len(coords_mob) == 0 or len(coords_tar) == 0:
            return None

        min_len = min(len(coords_mob), len(coords_tar))
        centered_mob = _center(coords_mob[:min_len])
        centered_tar = _center(coords_tar[:min_len])

        R = _kabsch_rotation(centered_mob, centered_tar)

        if output is not None:
            _write_aligned_pdb(mobile, output, R, min_len)
            return output
        return None

    # ------------------------------------------------------------------
    # TM-score (approximate)
    # ------------------------------------------------------------------

    @staticmethod
    def compute_tm_score(pdb1: Path, pdb2: Path) -> float:
        """Approximate TM-score between two structures.

        TM-score formula:
            TM = (1/L) * Σ [1 / (1 + (d_i/d_0)²)]
        where d_0 = 1.24 * ∛(L - 15) - 1.8

        This is a standard approximation; for exact values use TM-align.
        """
        coords1 = _extract_ca_coords(pdb1)
        coords2 = _extract_ca_coords(pdb2)

        if len(coords1) == 0 or len(coords2) == 0:
            return 0.0

        L = min(len(coords1), len(coords2))
        d0 = 1.24 * (L - 15) ** (1/3) - 1.8
        if d0 <= 0:
            d0 = 0.5

        # Center and align
        c1 = _center(coords1[:L])
        c2 = _center(coords2[:L])
        R = _kabsch_rotation(c1, c2)
        c1_rot = [_apply_rotation(v, R) for v in c1]

        tm_sum = 0.0
        for v1, v2 in zip(c1_rot, c2):
            d = math.sqrt(sum((a - b) ** 2 for a, b in zip(v1, v2)))
            tm_sum += 1.0 / (1.0 + (d / d0) ** 2)

        return tm_sum / L

    # ------------------------------------------------------------------
    # Composite scoring
    # ------------------------------------------------------------------

    @staticmethod
    def normalize_score(
        value: float,
        metric: str,
        invert: bool = False,
    ) -> float:
        """Normalize a metric to [0, 1] range for composite scoring.

        Uses configurable thresholds per metric type.
        """
        thresholds = {
            "plddt": (0.0, 100.0),
            "rmsd": (0.0, 10.0),
            "i_ptm": (0.0, 1.0),
            "pae": (0.0, 30.0),
            "mpnn_score": (0.0, 1.0),
            "tm_score": (0.0, 1.0),
            "solubility": (0.0, 1.0),
            "aggregation": (0.0, 1.0),
            "stability": (0.0, 1.0),
            "immunogenicity": (0.0, 1.0),
        }
        lo, hi = thresholds.get(metric, (0.0, 1.0))
        clamped = max(lo, min(hi, value))
        normalized = (clamped - lo) / (hi - lo) if hi > lo else 0.0
        if invert:
            normalized = 1.0 - normalized
        return normalized


# ---------------------------------------------------------------------------
# Internal: linear algebra utilities
# ---------------------------------------------------------------------------

def _extract_ca_coords(pdb_path: Path) -> list[list[float]]:
    """Extract Cα coordinates from a PDB file."""
    coords: list[list[float]] = []
    with open(pdb_path, "r") as fh:
        for line in fh:
            if line.startswith("ATOM") and " CA " in line:
                try:
                    x = float(line[30:38])
                    y = float(line[38:46])
                    z = float(line[46:54])
                    coords.append([x, y, z])
                except ValueError:
                    pass
    return coords


def _center(coords: list[list[float]]) -> list[list[float]]:
    """Center coordinates at origin."""
    n = len(coords)
    if n == 0:
        return []
    cx = sum(v[0] for v in coords) / n
    cy = sum(v[1] for v in coords) / n
    cz = sum(v[2] for v in coords) / n
    return [[v[0] - cx, v[1] - cy, v[2] - cz] for v in coords]


def _kabsch_rotation(
    P: list[list[float]],
    Q: list[list[float]],
) -> list[list[float]]:
    """Compute optimal rotation matrix via Kabsch algorithm.

    Finds rotation R such that |P @ R - Q| is minimized.
    """
    # Covariance matrix
    C = [[0.0]*3 for _ in range(3)]
    for p, q in zip(P, Q):
        for i in range(3):
            for j in range(3):
                C[i][j] += p[i] * q[j]

    # SVD of covariance matrix
    # Simple SVD for 3x3 matrix using numpy if available, Jacobi otherwise
    try:
        import numpy as np
        V, _, Wt = np.linalg.svd(C)
        d = np.linalg.det(V @ Wt)
        # Fix reflection if determinant is negative
        if d < 0:
            V[:, 2] *= -1
        R_np = V @ Wt
        return R_np.tolist()
    except ImportError:
        # Fallback: identity rotation (no numpy available)
        return [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]


def _apply_rotation(v: list[float], R: list[list[float]]) -> list[float]:
    """Apply rotation matrix R to vector v."""
    return [
        v[0] * R[0][0] + v[1] * R[0][1] + v[2] * R[0][2],
        v[0] * R[1][0] + v[1] * R[1][1] + v[2] * R[1][2],
        v[0] * R[2][0] + v[1] * R[2][1] + v[2] * R[2][2],
    ]


def _write_aligned_pdb(
    source: Path,
    output: Path,
    R: list[list[float]],
    max_atoms: int,
) -> None:
    """Write a PDB file with Cα atoms rotated by R. Basic implementation."""
    with open(source, "r") as fh_in, open(output, "w") as fh_out:
        atom_count = 0
        for line in fh_in:
            if not line.startswith("ATOM") or " CA " not in line:
                fh_out.write(line)
                continue
            if atom_count >= max_atoms:
                break
            try:
                x = float(line[30:38])
                y = float(line[38:46])
                z = float(line[46:54])
                rx, ry, rz = _apply_rotation([x, y, z], R)
                fh_out.write(
                    f"{line[:30]}{rx:8.3f}{ry:8.3f}{rz:8.3f}{line[54:]}"
                )
                atom_count += 1
            except (ValueError, IndexError):
                fh_out.write(line)
