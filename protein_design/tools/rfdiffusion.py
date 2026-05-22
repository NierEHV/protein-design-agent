from __future__ import annotations
"""RFdiffusion wrapper for protein backbone generation.

Supports: unconditional monomer, binder design, motif scaffolding,
symmetric oligomer design.

Real mode: calls RFdiffusion via subprocess (python scripts/run_inference.py).
Dry mode: generates structurally realistic backbone PDBs via PDBGenerator.
"""


import random
import string
from pathlib import Path
from typing import Optional

from ..core.config import RFdiffusionConfig
from ..core.exceptions import ToolExecutionError, ToolNotFoundError
from ..core.types import Backbone, DesignTask
from .base import ToolWrapper, find_executable
from .pdb_generator import PDBGenerator


class RFdiffusionWrapper(ToolWrapper):
    """Wrapper for RFdiffusion backbone generation."""

    tool_name = "RFdiffusion"
    install_url = "https://github.com/RosettaCommons/RFdiffusion"

    # ------------------------------------------------------------------
    # Availability
    # ------------------------------------------------------------------

    @classmethod
    def check_available(cls, install_dir: str = "") -> bool:
        """Check if RFdiffusion's run_inference.py is accessible."""
        script_name = "scripts/run_inference.py"
        if install_dir:
            return (Path(install_dir) / script_name).exists()
        return bool(find_executable("run_inference.py", install_dir))

    @classmethod
    def get_version(cls, install_dir: str = "") -> str:
        """Attempt to read version from git. Returns 'unknown' if not found."""
        try:
            import subprocess
            result = subprocess.run(
                ["git", "describe", "--tags", "--always"],
                cwd=install_dir or ".",
                capture_output=True, text=True, timeout=10,
            )
            return result.stdout.strip() or "unknown"
        except Exception:
            return "unknown"

    # ------------------------------------------------------------------
    # Real execution
    # ------------------------------------------------------------------

    def run(
        self,
        task: DesignTask,
        config: RFdiffusionConfig,
        output_dir: Path,
        use_gpu: bool = True,
    ) -> list[Backbone]:
        """Run RFdiffusion backbone generation.

        Constructs the contig string from the DesignTask and executes
        RFdiffusion's run_inference.py script.
        """
        output_dir = self._ensure_output_dir(output_dir)
        contig = task.contig_override or self._build_contig(task)

        cmd = self._build_command(task, config, contig, output_dir, use_gpu)
        result = self._run_command(
            cmd,
            cwd=config.rfdiffusion_dir or None,
            conda_env=config.conda_env,
        )

        return self._parse_output(output_dir, task, config)

    # ------------------------------------------------------------------
    # Dry run (mock)
    # ------------------------------------------------------------------

    def run_dry(
        self,
        task: DesignTask,
        config: RFdiffusionConfig,
        output_dir: Path,
        use_gpu: bool = True,
    ) -> list[Backbone]:
        """Generate structurally realistic backbone PDBs for testing.

        Uses PDBGenerator for proper secondary structure geometry
        (α-helix, β-strand, loop) with full backbone atoms (N, CA, C, O).
        """
        output_dir = self._ensure_output_dir(output_dir)
        backbones: list[Backbone] = []
        generator = PDBGenerator(seed=config.num_designs)

        lo, hi = task.length_range
        for i in range(config.num_designs):
            design_id = f"design_{i:04d}"
            length = random.randint(lo, hi)
            pdb_path = output_dir / f"{design_id}.pdb"
            atoms = generator.generate_backbone(length)
            generator.write_pdb(atoms, pdb_path, f"RFdiffusion dry-run {design_id}")
            backbones.append(Backbone(
                pdb_path=pdb_path,
                design_id=design_id,
                generation_params={
                    "contig": self._build_contig(task),
                    "length": length,
                    "dry_run": True,
                },
            ))

        return backbones

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build_contig(self, task: DesignTask) -> str:
        """Build the RFdiffusion contig string from the design task."""
        lo, hi = task.length_range

        if task.design_type.value == "binder":
            length = random.randint(lo, hi)
            return f"[B1-{length}/0 10-25]"
        elif task.design_type.value == "enzyme":
            length = random.randint(lo, hi)
            return f"[B1-{length}/0 5-20]"
        else:
            length = random.randint(lo, hi)
            return f"({length}-{length})"

    def _build_command(
        self,
        task: DesignTask,
        config: RFdiffusionConfig,
        contig: str,
        output_dir: Path,
        use_gpu: bool,
    ) -> list[str]:
        """Assemble the RFdiffusion command line."""
        prefix = str(output_dir / "design")
        cmd = [
            "python", "scripts/run_inference.py",
            f"contigmap.contigs={contig}",
            f"inference.output_prefix={prefix}",
            f"inference.num_designs={config.num_designs}",
            f"denoiser.noise_scale_ca=0",
            f"denoiser.noise_scale_frame=0",
            f"diffuser.T={config.timesteps}",
        ]
        if config.binder_mode and task.hotspot_residues:
            hotspots = ",".join(task.hotspot_residues)
            cmd.append(f"binder.hotspot_res={{{hotspots}}}")
        if config.symmetry:
            cmd.append(f"contigmap.symmetry={config.symmetry}")
        if not use_gpu:
            cmd.append("inference.device=cpu")
        return cmd

    def _parse_output(
        self,
        output_dir: Path,
        task: DesignTask,
        config: RFdiffusionConfig,
    ) -> list[Backbone]:
        """Parse RFdiffusion output PDB files into Backbone objects."""
        backbones: list[Backbone] = []
        pdb_files = sorted(output_dir.glob("design_*.pdb"))
        for pdb_file in pdb_files:
            design_id = pdb_file.stem
            backbones.append(Backbone(
                pdb_path=pdb_file,
                design_id=design_id,
                generation_params={
                    "contig": self._build_contig(task),
                    "config": config,
                },
            ))
        if not backbones:
            raise ToolExecutionError(
                f"RFdiffusion produced no PDB output in {output_dir}"
            )
        return backbones


# ---------------------------------------------------------------------------
# Synthetic PDB generation removed — use PDBGenerator instead
# ---------------------------------------------------------------------------
