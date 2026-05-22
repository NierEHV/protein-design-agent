from __future__ import annotations
"""Biophysical property prediction for protein sequence design.

Pure-Python implementations of:
  - Solubility (Wilkinson-Harrison charge/hydrophobicity model)
  - Aggregation propensity (TANGO-like hexapeptide scan)
  - Thermal stability (thermophilic amino acid composition)
  - Immunogenicity (MHC-I 9-mer motif scanning)
"""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class BiophysicalProperties:
    solubility: float
    aggregation: float
    stability: float
    immunogenicity: float
    details: dict = field(default_factory=dict)


# Kyte-Doolittle hydrophobicity scale
_KYTE_DOOLITTLE = {
    "A": 1.8, "C": 2.5, "D": -3.5, "E": -3.5, "F": 2.8,
    "G": -0.4, "H": -3.2, "I": 4.5, "K": -3.9, "L": 3.8,
    "M": 1.9, "N": -3.5, "P": -1.6, "Q": -3.5, "R": -4.5,
    "S": -0.8, "T": -0.7, "V": 4.2, "W": -0.9, "Y": -1.3,
}

# Charge at pH 7
_CHARGE_PH7 = {
    "D": -1, "E": -1, "K": 1, "R": 1, "H": 0.5,
    "A": 0, "C": 0, "F": 0, "G": 0, "I": 0,
    "L": 0, "M": 0, "N": 0, "P": 0, "Q": 0,
    "S": 0, "T": 0, "V": 0, "W": 0, "Y": 0,
}

# β-sheet propensity (Costantini et al., 2006)
_BETA_PROPENSITY = {
    "V": 1.70, "I": 1.60, "T": 1.20, "Y": 1.10, "W": 1.10,
    "F": 1.08, "L": 1.08, "C": 1.00, "M": 0.95, "A": 0.80,
    "R": 0.70, "G": 0.55, "H": 0.65, "Q": 0.70, "S": 0.65,
    "N": 0.55, "P": 0.35, "D": 0.50, "E": 0.60, "K": 0.65,
}

# Thermophilic vs mesophilic enrichment (Zeldovich et al., 2007)
# Positive values = enriched in thermophiles (stabilizing)
_THERMO_ENRICHMENT = {
    "E": 0.85, "R": 0.72, "K": 0.60, "I": 0.55, "V": 0.50,
    "P": 0.35, "Y": 0.30, "L": 0.25, "D": 0.15, "W": 0.10,
    "F": 0.05, "M": 0.05, "H": 0.00, "A": -0.10, "T": -0.15,
    "C": -0.20, "N": -0.55, "S": -0.60, "Q": -0.75, "G": -0.80,
}

# MHC-I position 2 anchor residues (strong binders)
_MHC1_P2_ANCHORS = set("PRKFMLYVWI")
# MHC-I C-terminus anchor residues
_MHC1_CTERM_ANCHORS = set("LIVMFYWAT")


class BiophysicalPredictor:
    """Predicts biophysical properties for designed protein sequences.

    All predict_* methods return (score: float, details: dict) where
    score is in [0, 1] with higher = better.
    """

    def predict_all(self, sequence: str) -> BiophysicalProperties:
        """Run all four biophysical predictions on a sequence."""
        solubility, sol_details = self.predict_solubility(sequence)
        aggregation, agg_details = self.predict_aggregation(sequence)
        stability, stab_details = self.predict_stability(sequence)
        immunogenicity, imm_details = self.predict_immunogenicity(sequence)

        return BiophysicalProperties(
            solubility=solubility,
            aggregation=aggregation,
            stability=stability,
            immunogenicity=immunogenicity,
            details={
                "solubility": sol_details,
                "aggregation": agg_details,
                "stability": stab_details,
                "immunogenicity": imm_details,
            },
        )

    # ------------------------------------------------------------------
    # Solubility — Wilkinson-Harrison model
    # ------------------------------------------------------------------

    def predict_solubility(self, sequence: str) -> tuple[float, dict]:
        """Predict solubility based on net charge and hydrophobicity.

        Reference: Wilkinson & Harrison (1991). Low charge + high
        hydrophobicity → poor solubility. High charge → good solubility.
        """
        n = len(sequence)
        if n == 0:
            return 0.0, {"error": "empty sequence"}

        net_charge = sum(_CHARGE_PH7.get(aa, 0) for aa in sequence)
        avg_hydrophobicity = sum(_KYTE_DOOLITTLE.get(aa, 0) for aa in sequence) / n

        # Charge score: absolute charge / length normalizes for sequence size
        # Higher charge density → better solubility
        charge_density = abs(net_charge) / n
        charge_score = min(1.0, charge_density / 0.15)  # 0.15 charge/res is excellent

        # Hydrophobicity score: lower is better for solubility
        # Average protein hydrophobicity is ~ -0.5 to +0.5
        # Very hydrophobic (>1.0) is bad for solubility
        hydro_score = 1.0 - min(1.0, max(0.0, (avg_hydrophobicity + 1.0) / 2.5))

        # Combined: charge is more important (0.6) than hydrophobicity (0.4)
        score = 0.6 * charge_score + 0.4 * hydro_score
        score = max(0.0, min(1.0, score))

        return score, {
            "net_charge": round(net_charge, 1),
            "charge_density": round(charge_density, 4),
            "avg_hydrophobicity": round(avg_hydrophobicity, 3),
            "charge_score": round(charge_score, 3),
            "hydro_score": round(hydro_score, 3),
        }

    # ------------------------------------------------------------------
    # Aggregation — TANGO-like hexapeptide scan
    # ------------------------------------------------------------------

    def predict_aggregation(self, sequence: str) -> tuple[float, dict]:
        """Predict aggregation propensity via 6-residue sliding window.

        TANGO-like approach: scans hexapeptides for β-sheet propensity.
        Windows with high average β-propensity are aggregation-prone.
        """
        n = len(sequence)
        window_size = 6
        if n < window_size:
            # Short sequence: use whole-sequence average
            avg_prop = sum(_BETA_PROPENSITY.get(aa, 0.65) for aa in sequence) / max(1, n)
            score = 1.0 - min(1.0, max(0.0, (avg_prop - 0.8) / 1.0))
            return score, {"avg_beta_propensity": round(avg_prop, 3), "n_windows": 1}

        window_scores: list[float] = []
        max_window = 0.0
        for i in range(n - window_size + 1):
            window = sequence[i:i + window_size]
            avg_prop = sum(_BETA_PROPENSITY.get(aa, 0.65) for aa in window) / window_size
            window_scores.append(avg_prop)
            if avg_prop > max_window:
                max_window = avg_prop

        # Score: highest window β-propensity indicates aggregation risk
        # β-propensity > 1.0 = aggregation-prone (threshold from TANGO)
        # Map to [0, 1]: 0.8 → 1.0 (safe), 1.5 → 0.0 (high risk)
        mean_top5 = sum(sorted(window_scores, reverse=True)[:5]) / 5 if len(window_scores) >= 5 else max_window
        score = 1.0 - min(1.0, max(0.0, (mean_top5 - 0.8) / 0.7))
        score = max(0.0, min(1.0, score))

        return score, {
            "max_window_propensity": round(max_window, 3),
            "mean_top5_propensity": round(mean_top5, 3),
            "n_windows": len(window_scores),
        }

    # ------------------------------------------------------------------
    # Stability — thermophilic amino acid composition
    # ------------------------------------------------------------------

    def predict_stability(self, sequence: str) -> tuple[float, dict]:
        """Predict thermal stability from amino acid composition.

        Uses thermophilic enrichment scores (Zeldovich et al., 2007).
        Sequences with thermophile-like composition score higher.
        """
        n = len(sequence)
        if n == 0:
            return 0.0, {"error": "empty sequence"}

        total_enrichment = sum(_THERMO_ENRICHMENT.get(aa, 0) for aa in sequence)
        avg_enrichment = total_enrichment / n

        # Normalize: mean enrichment of ~0.3 is highly stabilizing
        # Map [-0.5, 0.5] → [0, 1]
        score = (avg_enrichment + 0.5) / 1.0
        score = max(0.0, min(1.0, score))

        # Count stabilizing / destabilizing residues
        stabilizers = sum(1 for aa in sequence if _THERMO_ENRICHMENT.get(aa, 0) > 0.3)
        destabilizers = sum(1 for aa in sequence if _THERMO_ENRICHMENT.get(aa, 0) < -0.3)

        return score, {
            "avg_enrichment": round(avg_enrichment, 4),
            "stabilizing_residues": stabilizers,
            "destabilizing_residues": destabilizers,
            "stabilizer_fraction": round(stabilizers / n, 3),
        }

    # ------------------------------------------------------------------
    # Immunogenicity — MHC-I 9-mer motif scan
    # ------------------------------------------------------------------

    def predict_immunogenicity(self, sequence: str) -> tuple[float, dict]:
        """Predict immunogenicity via MHC-I 9-mer motif scanning.

        Scans for 9-mers with anchor residues at position 2 and
        C-terminus (position 9). Counts strong binding motifs.
        Lower count → better (less immunogenic).
        """
        n = len(sequence)
        window_size = 9
        if n < window_size:
            return 1.0, {"n_windows": 0, "strong_motifs": 0, "motif_density": 0.0}

        strong_motifs = 0
        motif_positions: list[int] = []
        for i in range(n - window_size + 1):
            window = sequence[i:i + window_size]
            p2 = window[1]   # position 2 (0-indexed)
            p9 = window[8]   # C-terminus (0-indexed)
            if p2 in _MHC1_P2_ANCHORS and p9 in _MHC1_CTERM_ANCHORS:
                strong_motifs += 1
                motif_positions.append(i)

        # Density of motifs: motifs per 100 residues
        motif_density = strong_motifs / (n - window_size + 1)
        # Score: 0 motifs = 1.0 (non-immunogenic), high density → lower score
        # Most human proteins have < 5 strong MHC-I motifs per 100aa
        score = 1.0 - min(1.0, motif_density / 0.15)
        score = max(0.0, min(1.0, score))

        return score, {
            "n_windows": n - window_size + 1,
            "strong_motifs": strong_motifs,
            "motif_density": round(motif_density, 4),
            "motif_positions": motif_positions[:10],  # first 10
        }
