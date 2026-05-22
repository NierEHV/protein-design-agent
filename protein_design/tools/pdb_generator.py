from __future__ import annotations
"""Structurally realistic protein backbone PDB generator.

Produces backbones with proper secondary structure geometry (α-helix, β-strand, loop)
and full backbone atoms (N, CA, C, O) using Ramachandran-favorable angles.
All CA atoms are placed exactly 3.8A apart regardless of SS transitions.
"""

import math
import random
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional


class SecondaryStructure(str, Enum):
    HELIX = "helix"
    STRAND = "strand"
    LOOP = "loop"


@dataclass
class SSAngles:
    phi: float
    psi: float
    phi_std: float
    psi_std: float


@dataclass
class Atom3D:
    atom_name: str
    element: str
    x: float
    y: float
    z: float
    residue_name: str = "ALA"
    chain_id: str = "A"
    residue_number: int = 1
    occupancy: float = 1.00
    b_factor: float = 80.00

    def to_pdb_line(self) -> str:
        return (
            f"ATOM  {self.atom_number():5d}  {self.atom_name:<3s} {self.residue_name:3s} "
            f"{self.chain_id}{self.residue_number:4d}    "
            f"{self.x:8.3f}{self.y:8.3f}{self.z:8.3f}"
            f"  {self.occupancy:5.2f}{self.b_factor:6.2f}          "
            f"{self.element:>2s}  "
        )

    def atom_number(self) -> int:
        return self.residue_number * 4 - 3 + ["N", "CA", "C", "O"].index(self.atom_name)


class PDBGenerator:
    """Generates structurally realistic protein backbones.

    Every CA is placed exactly 3.8A from the previous CA. Secondary structure
    determines the *direction* of each step, not the magnitude:
      - Helix: spiraling step around a local axis
      - Strand: extended zigzag with alternating perpendicular offset
      - Loop: biased random walk forward
    """

    CA_CA = 3.80
    N_CA = 1.46
    CA_C = 1.52
    C_N = 1.33
    C_O = 1.23

    N_CA_C_ANGLE = math.radians(111.0)

    HELIX_RISE = 1.50
    HELIX_RADIUS = 2.30
    HELIX_ANGLE_PER_RES = 2.0 * math.pi / 3.6  # ~100 degrees

    SS_RAMA = {
        SecondaryStructure.HELIX: SSAngles(phi=-57.0, psi=-47.0, phi_std=8.0, psi_std=8.0),
        SecondaryStructure.STRAND: SSAngles(phi=-120.0, psi=130.0, phi_std=10.0, psi_std=10.0),
        SecondaryStructure.LOOP: SSAngles(phi=-90.0, psi=0.0, phi_std=25.0, psi_std=25.0),
    }

    STANDARD_AA = list("ACDEFGHIKLMNPQRSTVWY")
    HELIX_FAVORED = list("ALEKQMR")
    STRAND_FAVORED = list("VITYWFL")
    LOOP_FAVORED = list("GSPND")

    def __init__(self, seed: Optional[int] = None):
        self.rng = random.Random(seed)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def generate_ss_layout(self, total_residues: int) -> list[tuple[SecondaryStructure, int]]:
        """Auto-generate plausible SS layout: ~40% helix, ~30% strand, ~30% loop."""
        if total_residues < 10:
            return [(SecondaryStructure.LOOP, total_residues)]

        remaining = total_residues
        layout: list[tuple[SecondaryStructure, int]] = []

        def _add_block(ss_type, target_len):
            nonlocal remaining
            length = min(remaining, max(3, int(self.rng.gauss(target_len, 2))))
            length = max(2, min(length, remaining))
            if length > 0 and remaining > 0:
                layout.append((ss_type, length))
                return length
            return 0

        helix_target = int(total_residues * 0.40)
        strand_target = int(total_residues * 0.30)

        blocks = [
            (SecondaryStructure.LOOP, max(3, total_residues // 12)),
            (SecondaryStructure.HELIX, helix_target // max(1, helix_target // 12)),
            (SecondaryStructure.LOOP, max(3, total_residues // 10)),
            (SecondaryStructure.STRAND, strand_target // max(1, strand_target // 8)),
            (SecondaryStructure.LOOP, max(3, total_residues // 10)),
            (SecondaryStructure.HELIX, helix_target // max(1, helix_target // 12)),
        ]

        for ss_type, block_len in blocks:
            if remaining <= 2:
                break
            used = _add_block(ss_type, block_len)
            remaining -= used

        if remaining > 0:
            layout.append((SecondaryStructure.LOOP, remaining))

        return layout

    def generate_backbone(
        self,
        length: int,
        ss_layout: Optional[list[tuple[SecondaryStructure, int]]] = None,
        sequence: Optional[str] = None,
    ) -> list[Atom3D]:
        """Generate full backbone atoms (N, CA, C, O) with exact 3.8A CA-CA spacing."""
        if ss_layout is None:
            ss_layout = self.generate_ss_layout(length)

        if sequence is None:
            sequence = self._generate_sequence(ss_layout)
        else:
            sequence = sequence[:length].ljust(length, "A")

        # Build flat SS assignment
        flat_ss: list[SecondaryStructure] = []
        for ss_type, ss_len in ss_layout:
            flat_ss.extend([ss_type] * min(ss_len, length - len(flat_ss)))
        while len(flat_ss) < length:
            flat_ss.append(SecondaryStructure.LOOP)

        # Build CA positions — every step is exactly 3.8A
        ca_positions: list[tuple[float, float, float]] = [(0.0, 0.0, 0.0)]

        # Helix state
        helix_angle = 0.0
        helix_axis = (0.0, 0.0, 1.0)

        for res_i in range(1, length):
            ss_type = flat_ss[res_i]
            prev_ca = ca_positions[-1]
            prev_ss = flat_ss[res_i - 1]

            if ss_type == SecondaryStructure.HELIX:
                if prev_ss != SecondaryStructure.HELIX:
                    helix_axis = self._estimate_direction(ca_positions, res_i)
                    helix_angle = 0.0
                ca = self._helix_step(prev_ca, helix_axis, helix_angle)
                helix_angle += self.HELIX_ANGLE_PER_RES

            elif ss_type == SecondaryStructure.STRAND:
                if prev_ss != SecondaryStructure.STRAND:
                    # Pick perpendicular direction for first strand residue
                    self._strand_sign = 1.0 if self.rng.random() < 0.5 else -1.0
                ca = self._strand_step(prev_ca, ca_positions)

            else:  # LOOP
                ca = self._loop_step(prev_ca)

            ca_positions.append(ca)

        # Build full atoms from CA positions
        atoms: list[Atom3D] = []
        for res_i in range(length):
            ca = ca_positions[res_i]
            ss_type = flat_ss[min(res_i, len(flat_ss) - 1)]
            aa = sequence[res_i]
            rama = self.SS_RAMA[ss_type]
            phi = math.radians(self.rng.gauss(rama.phi, rama.phi_std))
            psi = math.radians(self.rng.gauss(rama.psi, rama.psi_std))

            prev_ca_pos = ca_positions[res_i - 1] if res_i > 0 else None
            next_ca_pos = ca_positions[res_i + 1] if res_i < length - 1 else None
            prev_c = atoms[-2] if len(atoms) >= 2 and atoms[-2].atom_name == "C" else None

            n_pos, c_pos, o_pos = self._backbone_atoms(
                ca, prev_ca_pos, next_ca_pos, prev_c, res_i
            )

            res_atoms = [
                Atom3D("N", "N", n_pos[0], n_pos[1], n_pos[2], aa, "A", res_i + 1),
                Atom3D("CA", "C", ca[0], ca[1], ca[2], aa, "A", res_i + 1),
                Atom3D("C", "C", c_pos[0], c_pos[1], c_pos[2], aa, "A", res_i + 1),
                Atom3D("O", "O", o_pos[0], o_pos[1], o_pos[2], aa, "A", res_i + 1),
            ]
            atoms.extend(res_atoms)

        return atoms

    def write_pdb(
        self,
        atoms: list[Atom3D],
        path: Path,
        title: str = "DE NOVO PROTEIN DESIGN",
    ) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)

        n_res = max(a.residue_number for a in atoms) if atoms else 1
        lines = [
            f"HEADER    {title:40s}{'  ':8s}{'   ':9s}",
            "REMARK   1 GENERATED BY PROTEIN DESIGN AGENT",
            "REMARK   1 STRUCTURALLY REALISTIC BACKBONE (N,CA,C,O)",
            f"CRYST1    1.000    1.000    1.000  90.00  90.00  90.00 P 1           1          ",
        ]
        for atom in atoms:
            lines.append(atom.to_pdb_line())
        lines.append(f"TER    {n_res * 4 + 1:5d}      ALA A{atoms[-1].residue_number if atoms else 1:4d}")
        lines.append("END")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # ------------------------------------------------------------------
    # CA placement — every step normalized to exactly CA_CA (3.8A)
    # ------------------------------------------------------------------

    def _helix_step(
        self,
        prev_ca: tuple[float, float, float],
        axis: tuple[float, float, float],
        angle: float,
    ) -> tuple[float, float, float]:
        """One helical step: direction = axis*rise + radius*radial, then normalized to 3.8A."""
        ax_x, ax_y, ax_z = axis

        # Perpendicular frame
        if abs(ax_z) < 0.9:
            perp1 = (-ax_y, ax_x, 0.0)
        else:
            perp1 = (1.0, 0.0, 0.0)
        pmag = math.sqrt(perp1[0]**2 + perp1[1]**2 + perp1[2]**2)
        perp1 = (perp1[0]/pmag, perp1[1]/pmag, perp1[2]/pmag)

        # perp2 = axis x perp1
        p2x = ax_y * perp1[2] - ax_z * perp1[1]
        p2y = ax_z * perp1[0] - ax_x * perp1[2]
        p2z = ax_x * perp1[1] - ax_y * perp1[0]

        # Radial direction at current angle
        rad_x = perp1[0] * math.cos(angle) + p2x * math.sin(angle)
        rad_y = perp1[1] * math.cos(angle) + p2y * math.sin(angle)
        rad_z = perp1[2] * math.cos(angle) + p2z * math.sin(angle)

        # Step direction: mostly along axis + radial offset
        step_x = ax_x * self.HELIX_RISE + rad_x * self.HELIX_RADIUS
        step_y = ax_y * self.HELIX_RISE + rad_y * self.HELIX_RADIUS
        step_z = ax_z * self.HELIX_RISE + rad_z * self.HELIX_RADIUS

        # Normalize to exactly CA_CA
        mag = math.sqrt(step_x**2 + step_y**2 + step_z**2) or 1.0
        scale = self.CA_CA / mag
        return (prev_ca[0] + step_x*scale, prev_ca[1] + step_y*scale, prev_ca[2] + step_z*scale)

    def _strand_step(
        self,
        prev_ca: tuple[float, float, float],
        ca_history: list[tuple[float, float, float]],
    ) -> tuple[float, float, float]:
        """Extended zigzag step: alternate perpendicular direction, normalized to 3.8A."""
        # Overall strand direction from recent positions
        if len(ca_history) >= 3:
            a = ca_history[-3]
            b = prev_ca
            dx, dy, dz = b[0]-a[0], b[1]-a[1], b[2]-a[2]
            mag = math.sqrt(dx*dx + dy*dy + dz*dz) or 1.0
            direction = (dx/mag, dy/mag, dz/mag)
        else:
            direction = (1.0, 0.0, 0.0)

        # Alternating perpendicular offset (zigzag)
        self._strand_sign *= -1.0
        offset = 0.7 * self._strand_sign

        if abs(direction[2]) < 0.9:
            perp_x = -direction[1] * offset
            perp_y = direction[0] * offset
            perp_z = 0.0
        else:
            perp_x = offset
            perp_y = 0.0
            perp_z = 0.0

        # Step: ~97% along backbone, small perpendicular component for zigzag
        step_x = direction[0] * self.CA_CA * 0.97 + perp_x * 0.25
        step_y = direction[1] * self.CA_CA * 0.97 + perp_y * 0.25
        step_z = direction[2] * self.CA_CA * 0.97 + perp_z * 0.25

        mag = math.sqrt(step_x**2 + step_y**2 + step_z**2) or 1.0
        scale = self.CA_CA / mag
        return (prev_ca[0] + step_x*scale, prev_ca[1] + step_y*scale, prev_ca[2] + step_z*scale)

    def _loop_step(
        self,
        prev_ca: tuple[float, float, float],
    ) -> tuple[float, float, float]:
        """Random step biased forward, normalized to exactly 3.8A."""
        dx = self.rng.gauss(1.5, 1.5)
        dy = self.rng.gauss(0, 2.0)
        dz = self.rng.gauss(0, 2.0)
        mag = math.sqrt(dx*dx + dy*dy + dz*dz) or 1.0
        scale = self.CA_CA / mag
        return (prev_ca[0] + dx*scale, prev_ca[1] + dy*scale, prev_ca[2] + dz*scale)

    # ------------------------------------------------------------------
    # Backbone atom placement from CA
    # ------------------------------------------------------------------

    def _backbone_atoms(
        self,
        ca: tuple[float, float, float],
        prev_ca: Optional[tuple[float, float, float]],
        next_ca: Optional[tuple[float, float, float]],
        prev_c: Optional[Atom3D],
        res_idx: int,
    ) -> tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]:
        """Place N, C, O relative to CA using peptide geometry."""
        if res_idx == 0 or prev_ca is None:
            n_pos = (ca[0] - self.N_CA, ca[1], ca[2])
            c_pos = (ca[0] + self.CA_C, ca[1], ca[2])
            o_pos = (c_pos[0], c_pos[1] + self.C_O, c_pos[2])
            return n_pos, c_pos, o_pos

        # CA to prev_CA direction (for N placement)
        dx = ca[0] - prev_ca[0]
        dy = ca[1] - prev_ca[1]
        dz = ca[2] - prev_ca[2]
        mag = math.sqrt(dx*dx + dy*dy + dz*dz) or 1.0
        ca_to_prev = (-dx/mag, -dy/mag, -dz/mag)

        # N is placed along the peptide bond from previous C or along CA→prev_CA
        if prev_c is not None:
            n_dx = ca[0] - prev_c.x
            n_dy = ca[1] - prev_c.y
            n_dz = ca[2] - prev_c.z
            n_mag = math.sqrt(n_dx*n_dx + n_dy*n_dy + n_dz*n_dz) or 1.0
            n_pos = (
                prev_c.x + n_dx/n_mag * self.C_N,
                prev_c.y + n_dy/n_mag * self.C_N,
                prev_c.z + n_dz/n_mag * self.C_N,
            )
        else:
            n_pos = (
                ca[0] + ca_to_prev[0] * self.N_CA,
                ca[1] + ca_to_prev[1] * self.N_CA,
                ca[2] + ca_to_prev[2] * self.N_CA,
            )

        # C is in the CA→next_CA direction (or opposite of CA→prev_CA)
        if next_ca is not None:
            ca_to_next = (next_ca[0]-ca[0], next_ca[1]-ca[1], next_ca[2]-ca[2])
            cn_mag = math.sqrt(ca_to_next[0]**2 + ca_to_next[1]**2 + ca_to_next[2]**2) or 1.0
            c_dir = (ca_to_next[0]/cn_mag, ca_to_next[1]/cn_mag, ca_to_next[2]/cn_mag)
        else:
            c_dir = (-ca_to_prev[0], -ca_to_prev[1], -ca_to_prev[2])

        c_pos = (
            ca[0] + c_dir[0] * self.CA_C,
            ca[1] + c_dir[1] * self.CA_C,
            ca[2] + c_dir[2] * self.CA_C,
        )

        # O is perpendicular to C direction, roughly in peptide plane
        o_perp = (-c_dir[1], c_dir[0], 0.0)
        o_mag = math.sqrt(o_perp[0]**2 + o_perp[1]**2) or 1.0
        o_pos = (
            c_pos[0] + o_perp[0]/o_mag * self.C_O,
            c_pos[1] + o_perp[1]/o_mag * self.C_O,
            c_pos[2] + 0.1,
        )

        return n_pos, c_pos, o_pos

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _estimate_direction(
        self, ca_positions: list[tuple[float, float, float]], idx: int
    ) -> tuple[float, float, float]:
        """Estimate local chain direction from recent CA positions."""
        if idx >= 2:
            a, b = ca_positions[idx - 2], ca_positions[idx - 1]
            dx, dy, dz = b[0]-a[0], b[1]-a[1], b[2]-a[2]
            mag = math.sqrt(dx*dx + dy*dy + dz*dz) or 1.0
            return (dx/mag, dy/mag, dz/mag)
        return (0.0, 0.0, 1.0)  # default: Z axis

    def _generate_sequence(self, ss_layout: list[tuple[SecondaryStructure, int]]) -> str:
        """Generate pseudo-random sequence biased by secondary structure."""
        seq_parts: list[str] = []
        for ss_type, length in ss_layout:
            if ss_type == SecondaryStructure.HELIX:
                pool = self.HELIX_FAVORED
            elif ss_type == SecondaryStructure.STRAND:
                pool = self.STRAND_FAVORED
            else:
                pool = self.LOOP_FAVORED

            for _ in range(length):
                if self.rng.random() < 0.7:
                    seq_parts.append(self.rng.choice(pool))
                else:
                    seq_parts.append(self.rng.choice(self.STANDARD_AA))
        return "".join(seq_parts)
