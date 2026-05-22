from __future__ import annotations
"""PDB file utilities: reading, writing, parsing, and format conversion."""

from pathlib import Path
from typing import Optional


# Standard 3-letter to 1-letter amino acid code mapping
AA_3TO1: dict[str, str] = {
    "ALA": "A", "CYS": "C", "ASP": "D", "GLU": "E", "PHE": "F",
    "GLY": "G", "HIS": "H", "ILE": "I", "LYS": "K", "LEU": "L",
    "MET": "M", "ASN": "N", "PRO": "P", "GLN": "Q", "ARG": "R",
    "SER": "S", "THR": "T", "VAL": "V", "TRP": "W", "TYR": "Y",
    # Non-standard
    "MSE": "M", "SEC": "U", "PYL": "O",
}

AA_1TO3: dict[str, str] = {v: k for k, v in AA_3TO1.items()}


def read_pdb(path: Path) -> list[dict[str, str]]:
    """Read a PDB file and return a list of atom records.

    Each record is a dict with keys: record_type, atom_number, atom_name,
    residue_name, chain_id, residue_number, x, y, z, occupancy, bfactor.
    """
    atoms: list[dict[str, str]] = []
    with open(path, "r") as fh:
        for line in fh:
            if not (line.startswith("ATOM") or line.startswith("HETATM")):
                continue
            atoms.append({
                "record_type": line[0:6].strip(),
                "atom_number": line[6:11].strip(),
                "atom_name": line[12:16].strip(),
                "alt_loc": line[16].strip(),
                "residue_name": line[17:20].strip(),
                "chain_id": line[21].strip(),
                "residue_number": line[22:26].strip(),
                "insertion_code": line[26].strip(),
                "x": line[30:38].strip(),
                "y": line[38:46].strip(),
                "z": line[46:54].strip(),
                "occupancy": line[54:60].strip(),
                "bfactor": line[60:66].strip(),
                "element": line[76:78].strip(),
            })
    return atoms


def extract_chains(pdb_path: Path) -> list[str]:
    """Get unique chain IDs from a PDB file."""
    chains: set[str] = set()
    with open(pdb_path, "r") as fh:
        for line in fh:
            if line.startswith("ATOM"):
                chain = line[21].strip()
                if chain:
                    chains.add(chain)
    return sorted(chains)


def extract_sequence(pdb_path: Path, chain: str = "A") -> str:
    """Extract amino acid sequence from PDB Cα atoms.

    Returns the 1-letter amino acid sequence for the specified chain.
    """
    residues: dict[int, str] = {}
    with open(pdb_path, "r") as fh:
        for line in fh:
            if not line.startswith("ATOM"):
                continue
            if " CA " not in line:
                continue
            if line[21].strip() != chain:
                continue
            try:
                res_num = int(line[22:26].strip())
            except ValueError:
                continue
            res_name = line[17:20].strip()
            aa = AA_3TO1.get(res_name, "X")
            if res_num not in residues:
                residues[res_num] = aa

    return "".join(residues[k] for k in sorted(residues))


def extract_ca_coords(pdb_path: Path, chain: str = "") -> list[tuple[float, float, float]]:
    """Extract Cα coordinates from a PDB file.

    If chain is specified, only that chain is extracted.
    """
    coords: list[tuple[float, float, float]] = []
    with open(pdb_path, "r") as fh:
        for line in fh:
            if not line.startswith("ATOM"):
                continue
            if " CA " not in line:
                continue
            if chain and line[21].strip() != chain:
                continue
            try:
                x = float(line[30:38])
                y = float(line[38:46])
                z = float(line[46:54])
                coords.append((x, y, z))
            except ValueError:
                pass
    return coords


def pdb_to_fasta(pdb_path: Path, chain: str = "A") -> str:
    """Convert a PDB chain to FASTA format."""
    pdb_path = Path(pdb_path)
    seq = extract_sequence(pdb_path, chain)
    seq_name = pdb_path.stem
    lines = [f">{seq_name}|Chain_{chain}"]
    for i in range(0, len(seq), 60):
        lines.append(seq[i:i+60])
    return "\n".join(lines)


def write_pdb(
    path: Path,
    atoms: list[dict[str, str]],
    crystallographic_data: Optional[str] = None,
) -> None:
    """Write a minimal PDB file from atom records."""
    with open(path, "w") as fh:
        if crystallographic_data:
            fh.write(crystallographic_data)
        for i, atom in enumerate(atoms, 1):
            fh.write(
                f"{atom.get('record_type', 'ATOM'):6s}"
                f"{atom.get('atom_number', str(i)):>5s} "
                f"{atom.get('atom_name', 'CA'):<4s}"
                f"{atom.get('alt_loc', ''):1s}"
                f"{atom.get('residue_name', 'ALA'):3s} "
                f"{atom.get('chain_id', 'A'):1s}"
                f"{atom.get('residue_number', str(i)):>4s}"
                f"{atom.get('insertion_code', ''):1s}   "
                f"{atom.get('x', '0.000'):>8s}"
                f"{atom.get('y', '0.000'):>8s}"
                f"{atom.get('z', '0.000'):>8s}"
                f"{atom.get('occupancy', '1.00'):>6s}"
                f"{atom.get('bfactor', '0.00'):>6s}          "
                f"{atom.get('element', 'C'):>2s}\n"
            )
        fh.write("TER\nEND\n")


def renumber_residues(
    pdb_path: Path,
    output_path: Path,
    start: int = 1,
) -> None:
    """Renumber residues in a PDB file starting from a given number."""
    with open(pdb_path, "r") as fh_in, open(output_path, "w") as fh_out:
        prev_res = None
        res_num = start - 1
        for line in fh_in:
            if line.startswith("ATOM") or line.startswith("HETATM"):
                current_res = line[22:27]
                if current_res != prev_res:
                    res_num += 1
                    prev_res = current_res
                fh_out.write(
                    f"{line[:22]}{res_num:>4d}{line[27:]}"
                )
            else:
                fh_out.write(line)


def count_residues(pdb_path: Path, chain: str = "") -> int:
    """Count unique residues in a PDB file."""
    residues: set[str] = set()
    with open(pdb_path, "r") as fh:
        for line in fh:
            if line.startswith("ATOM") and " CA " in line:
                if chain and line[21].strip() != chain:
                    continue
                residues.add(line[22:27])
    return len(residues)
