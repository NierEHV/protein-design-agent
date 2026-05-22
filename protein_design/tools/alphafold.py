from __future__ import annotations
"""AlphaFold2/3 wrapper for structure validation.

Predicts the 3D structure from a designed amino acid sequence and
extracts quality metrics: pLDDT, pAE, i_pTM, and RMSD to the
original backbone.

Real mode: calls AlphaFold via subprocess (python run_alphafold.py).
Dry mode: generates synthetic validation results using PDBGenerator.
"""


import json
import random
from pathlib import Path
from typing import Optional

from ..core.config import AlphaFoldConfig
from ..core.exceptions import ToolExecutionError, ToolNotFoundError
from ..core.types import Backbone, SequenceDesign, ValidationResult
from .base import ToolWrapper, find_executable
from .pdb_generator import PDBGenerator


class AlphaFoldWrapper(ToolWrapper):
    """Wrapper for AlphaFold2/3 structure prediction and validation."""

    tool_name = "AlphaFold"
    install_url = "https://github.com/google-deepmind/alphafold3"

    # ------------------------------------------------------------------
    # Availability
    # ------------------------------------------------------------------

    @classmethod
    def check_available(cls, install_dir: str = "") -> bool:
        script = "run_alphafold.py"
        if install_dir:
            return (Path(install_dir) / script).exists()
        return bool(find_executable(script, install_dir))

    @classmethod
    def get_version(cls, install_dir: str = "") -> str:
        return "unknown"

    # ------------------------------------------------------------------
    # Real execution
    # ------------------------------------------------------------------

    def run(
        self,
        sequence_designs: list[SequenceDesign],
        config: AlphaFoldConfig,
        output_dir: Path,
        use_gpu: bool = True,
    ) -> list[ValidationResult]:
        """Run AlphaFold prediction for each sequence design.

        For binder designs, computes i_pTM and interface PAE.
        For all designs, computes pLDDT, mean PAE, and RMSD to backbone.
        """
        output_dir = self._ensure_output_dir(output_dir)
        results: list[ValidationResult] = []

        for design in sequence_designs:
            design_dir = output_dir / design.backbone.design_id
            design_dir.mkdir(parents=True, exist_ok=True)

            cmd = self._build_command(design, config, design_dir, use_gpu)
            self._run_command(
                cmd,
                cwd=config.alphafold_dir or None,
                conda_env=config.conda_env,
            )

            result = self._parse_output(design, design_dir, config)
            results.append(result)

        return results

    # ------------------------------------------------------------------
    # Dry run (mock)
    # ------------------------------------------------------------------

    def run_dry(
        self,
        sequence_designs: list[SequenceDesign],
        config: AlphaFoldConfig,
        output_dir: Path,
        use_gpu: bool = True,
    ) -> list[ValidationResult]:
        """Generate synthetic validation results for testing.

        Produces results with realistic distributions:
        - Most designs have good pLDDT (>80)
        - Some have poor metrics (simulating failures)
        - For binders, i_pTM is correlated with pLDDT
        """
        output_dir = self._ensure_output_dir(output_dir)
        results: list[ValidationResult] = []

        for design in sequence_designs:
            design_dir = output_dir / design.backbone.design_id
            design_dir.mkdir(parents=True, exist_ok=True)

            # Generate realistic metrics
            # ~70% of designs are "good", ~30% are "poor"
            if random.random() < 0.7:
                plddt = random.uniform(80.0, 95.0)
                rmsd = random.uniform(0.5, 1.8)
                i_ptm = random.uniform(0.55, 0.90) if random.random() < 0.8 else 0.0
                pae = random.uniform(3.0, 8.0)
                status = "success"
            else:
                plddt = random.uniform(45.0, 78.0)
                rmsd = random.uniform(2.5, 8.0)
                i_ptm = random.uniform(0.1, 0.45)
                pae = random.uniform(12.0, 25.0)
                status = "low_confidence"

            # Write synthetic predicted PDB with realistic backbone geometry
            pred_pdb = design_dir / f"{design.backbone.design_id}_pred.pdb"
            _write_af_prediction_pdb(pred_pdb, design.sequence, plddt)

            # Generate per-residue pLDDT
            seq_len = len(design.sequence)
            plddt_per_res = [
                plddt + random.uniform(-5, 5) for _ in range(seq_len)
            ]

            results.append(ValidationResult(
                sequence_design=design,
                predicted_pdb=pred_pdb,
                plddt=plddt,
                plddt_per_residue=plddt_per_res,
                rmsd=rmsd,
                i_ptm=i_ptm,
                pae=pae,
                status=status,
            ))

        return results

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _build_command(
        self,
        design: SequenceDesign,
        config: AlphaFoldConfig,
        output_dir: Path,
        use_gpu: bool,
    ) -> list[str]:
        """Assemble the AlphaFold command line."""
        cmd = [
            "python", "run_alphafold.py",
            "--fasta_paths", str(design.fasta_path),
            "--output_dir", str(output_dir),
            "--model_preset", config.model_preset,
            "--max_template_date", config.max_template_date,
            "--num_recycle", str(config.num_recycle),
        ]
        if config.data_dir:
            cmd += ["--data_dir", config.data_dir]
        if use_gpu:
            cmd.append("--use_gpu")
        if config.amber_relax:
            cmd.append("--amber_relax")
        return cmd

    def _parse_output(
        self,
        design: SequenceDesign,
        output_dir: Path,
        config: AlphaFoldConfig,
    ) -> ValidationResult:
        """Parse AlphaFold output: find predicted PDB, extract metrics."""
        # Find the predicted PDB
        pred_pdbs = list(output_dir.glob("*_unrelaxed_rank_001*.pdb"))
        if not pred_pdbs:
            pred_pdbs = list(output_dir.glob("*_relaxed_rank_001*.pdb"))
        if not pred_pdbs:
            pred_pdbs = list(output_dir.glob("*.pdb"))

        if not pred_pdbs:
            raise ToolExecutionError(
                f"AlphaFold produced no PDB output in {output_dir}"
            )

        pred_pdb = pred_pdbs[0]

        # Extract pLDDT from B-factors
        plddt, plddt_per_res = _extract_plddt_from_pdb(pred_pdb)

        # Parse PAE matrix
        pae_json = output_dir / "pae_output.json"
        pae = _extract_mean_pae(pae_json) if pae_json.exists() else float("inf")

        # Parse confidence JSON for i_pTM
        conf_json = output_dir / "confidence.json"
        i_ptm = 0.0
        if conf_json.exists():
            with open(conf_json, "r") as fh:
                conf = json.load(fh)
            i_ptm = conf.get("iptm", conf.get("i_ptm", 0.0))

        return ValidationResult(
            sequence_design=design,
            predicted_pdb=pred_pdb,
            plddt=plddt,
            plddt_per_residue=plddt_per_res,
            rmsd=float("inf"),  # Computed later by StructureAnalyzer
            i_ptm=i_ptm,
            pae=pae,
            pae_matrix_path=pae_json if pae_json.exists() else None,
            status="success" if plddt >= 70.0 else "low_confidence",
        )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _extract_plddt_from_pdb(pdb_path: Path) -> tuple[float, list[float]]:
    """Extract per-residue pLDDT from AlphaFold PDB B-factor column.

    AlphaFold stores pLDDT in the B-factor column (columns 61-66).
    If no CA atoms are found, default to 50.0.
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


def _extract_mean_pae(pae_path: Path) -> float:
    """Compute mean PAE from an AlphaFold PAE matrix JSON file."""
    try:
        with open(pae_path, "r") as fh:
            data = json.load(fh)
        # AlphaFold format: {"pae": [[...], ...]} or {"predicted_aligned_error": [[...], ...]}
        matrix = data.get("pae") or data.get("predicted_aligned_error", [])
        if not matrix:
            return float("inf")
        total = 0.0
        count = 0
        for row in matrix:
            for val in row:
                total += val
                count += 1
        return total / count if count > 0 else float("inf")
    except (json.JSONDecodeError, FileNotFoundError):
        return float("inf")


def _write_af_prediction_pdb(
    out_path: Path,
    sequence: str,
    mean_plddt: float,
) -> None:
    """Write a synthetic AlphaFold-style predicted PDB using PDBGenerator.

    Generates a structurally realistic backbone (N, CA, C, O atoms) and
    sets B-factors to per-residue pLDDT values.
    """
    generator = PDBGenerator(seed=hash(sequence) % (2**31))
    atoms = generator.generate_backbone(len(sequence), sequence=sequence)

    # Set B-factors to pLDDT with per-residue variation
    for atom in atoms:
        residue_plddt = mean_plddt + random.uniform(-5, 5)
        atom.b_factor = min(99.99, max(0.0, residue_plddt))

    generator.write_pdb(atoms, out_path, "AlphaFold prediction (dry-run)")
