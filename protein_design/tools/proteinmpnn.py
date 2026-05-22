from __future__ import annotations
"""ProteinMPNN / LigandMPNN wrapper for protein sequence design.

Given a protein backbone (PDB), predicts the optimal amino acid sequence
that will stably fold into that structure.

Real mode: calls ProteinMPNN via subprocess (python protein_mpnn_run.py).
Dry mode: generates random amino acid sequences of the correct length.
"""


import random
from pathlib import Path
from typing import Optional

from ..core.config import ProteinMPNNConfig
from ..core.exceptions import ToolExecutionError, ToolNotFoundError
from ..core.types import Backbone, SequenceDesign
from .base import ToolWrapper, find_executable


class ProteinMPNNWrapper(ToolWrapper):
    """Wrapper for ProteinMPNN / LigandMPNN sequence design."""

    tool_name = "ProteinMPNN"
    install_url = "https://github.com/dauparas/ProteinMPNN"

    # ------------------------------------------------------------------
    # Availability
    # ------------------------------------------------------------------

    @classmethod
    def check_available(cls, install_dir: str = "") -> bool:
        script = "protein_mpnn_run.py"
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
        backbones: list[Backbone],
        config: ProteinMPNNConfig,
        output_dir: Path,
        use_gpu: bool = True,
    ) -> list[SequenceDesign]:
        """Run ProteinMPNN sequence design on each backbone.

        For each input backbone, generates num_sequences_per_backbone
        sequence variants at the specified sampling temperature.
        """
        output_dir = self._ensure_output_dir(output_dir)
        designs: list[SequenceDesign] = []

        for backbone in backbones:
            cmd = self._build_command(backbone, config, output_dir, use_gpu)
            self._run_command(
                cmd,
                cwd=config.proteinmpnn_dir or None,
                conda_env=config.conda_env,
            )
            backbone_designs = self._parse_output(
                output_dir, backbone, config
            )
            designs.extend(backbone_designs)

        return designs

    # ------------------------------------------------------------------
    # Dry run (mock)
    # ------------------------------------------------------------------

    def run_dry(
        self,
        backbones: list[Backbone],
        config: ProteinMPNNConfig,
        output_dir: Path,
        use_gpu: bool = True,
    ) -> list[SequenceDesign]:
        """Generate synthetic sequences for testing."""
        output_dir = self._ensure_output_dir(output_dir)
        designs: list[SequenceDesign] = []

        for backbone in backbones:
            # Read backbone length from PDB
            length = _estimate_pdb_length(backbone.pdb_path)
            for seq_idx in range(config.num_sequences_per_backbone):
                seq = "".join(
                    random.choice("ACDEFGHIKLMNPQRSTVWY")
                    for _ in range(length)
                )
                fasta_path = (
                    output_dir / f"{backbone.design_id}_seq{seq_idx:02d}.fasta"
                )
                _write_fasta(fasta_path, backbone.design_id, seq)

                # Score inversely correlated with temperature
                score = 0.85 + random.gauss(0, 0.05) * (1 + config.sampling_temperature)
                designs.append(SequenceDesign(
                    backbone=backbone,
                    sequence=seq,
                    fasta_path=fasta_path,
                    mpnn_score=min(1.0, max(0.0, score)),
                    temperature=config.sampling_temperature,
                    seq_index=seq_idx,
                ))

        return designs

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _build_command(
        self,
        backbone: Backbone,
        config: ProteinMPNNConfig,
        output_dir: Path,
        use_gpu: bool,
    ) -> list[str]:
        prefix = str(output_dir / backbone.design_id)
        cmd = [
            "python", "protein_mpnn_run.py",
            "--pdb_path", str(backbone.pdb_path),
            "--out_folder", str(output_dir),
            "--num_seq_per_target", str(config.num_sequences_per_backbone),
            "--sampling_temp", str(config.sampling_temperature),
            "--backbone_noise", str(config.backbone_noise),
            "--model_name", config.model_name,
        ]
        if config.fixed_residues:
            cmd += ["--fixed_residues", ",".join(config.fixed_residues)]
        if config.tied_residues:
            cmd += ["--tied_residues", ",".join(config.tied_residues)]
        if not use_gpu:
            cmd.append("--use_cpu")
        return cmd

    def _parse_output(
        self,
        output_dir: Path,
        backbone: Backbone,
        config: ProteinMPNNConfig,
    ) -> list[SequenceDesign]:
        """Parse ProteinMPNN FASTA output into SequenceDesign objects."""
        designs: list[SequenceDesign] = []
        # ProteinMPNN outputs: {prefix}_seq{idx}.fa
        for seq_idx in range(config.num_sequences_per_backbone):
            fasta_path = output_dir / f"{backbone.design_id}_seq{seq_idx:02d}.fa"
            if not fasta_path.exists():
                fasta_path = output_dir / f"{backbone.design_id}_{seq_idx:02d}.fa"
            if not fasta_path.exists():
                continue

            sequence, score = _parse_mpnn_fasta(fasta_path)
            designs.append(SequenceDesign(
                backbone=backbone,
                sequence=sequence,
                fasta_path=fasta_path,
                mpnn_score=score,
                temperature=config.sampling_temperature,
                seq_index=seq_idx,
            ))
        return designs


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _estimate_pdb_length(pdb_path: Path) -> int:
    """Count CA atoms in a PDB to estimate chain length."""
    if not pdb_path.exists():
        return random.randint(50, 200)
    count = 0
    with open(pdb_path, "r") as fh:
        for line in fh:
            if line.startswith("ATOM") and " CA " in line:
                count += 1
    return count or random.randint(50, 200)


def _write_fasta(path: Path, header: str, sequence: str) -> None:
    """Write a FASTA file."""
    with open(path, "w") as fh:
        fh.write(f">{header}\n")
        for i in range(0, len(sequence), 60):
            fh.write(sequence[i:i+60] + "\n")


def _parse_mpnn_fasta(path: Path) -> tuple[str, float]:
    """Parse a ProteinMPNN-generated FASTA file.

    Returns (sequence, score). ProteinMPNN typically puts the score
    in the FASTA header.
    """
    sequence_parts: list[str] = []
    score = 0.85  # default

    with open(path, "r") as fh:
        for line in fh:
            line = line.strip()
            if line.startswith(">"):
                # Try to extract score from header: ">T=0.1, score=0.92, ..."
                if "score=" in line:
                    try:
                        score_str = line.split("score=")[1].split(",")[0]
                        score = float(score_str)
                    except (ValueError, IndexError):
                        pass
            else:
                sequence_parts.append(line)

    sequence = "".join(sequence_parts)
    return sequence, score
