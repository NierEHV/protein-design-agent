# L2 — Domain Facts: Protein Design

Stable factual knowledge for computational protein design.
Loaded on-demand when L1 index indicates relevance.

---

## §1 Protein Backbone Geometry

Protein backbones are defined by three torsion angles per residue:
- **φ (phi)**: N-Cα bond rotation
- **ψ (psi)**: Cα-C bond rotation
- **ω (omega)**: C-N peptide bond (~180° trans, ~0° cis for Pro)

Ramachandran-allowed regions:
- α-helix: φ≈-57°, ψ≈-47°
- β-sheet: φ≈-120°, ψ≈+120°
- Left-handed α-helix: φ≈+60°, ψ≈+40°

Cα-Cα distance: ~3.8 Å

---

## §2 Amino Acid Properties

### Hydrophobic
A(1.8), C(2.5), F(2.8), I(4.5), L(3.8), M(1.9), V(4.2), W(-0.9)

### Polar
N(-3.5), Q(-3.5), S(-0.8), T(-0.7), Y(-1.3)

### Charged (+)
K(-3.9), R(-4.5), H(-3.2)

### Charged (-)
D(-3.5), E(-3.5)

### Special
G(-0.4): flexible, no side chain
P(-1.6): rigid, kink-inducer
C(2.5): disulfide bonds (avoid in de novo design unless needed)

Numbers in parentheses: Kyte-Doolittle hydrophobicity scale.

---

## §3 Quality Metrics

### pLDDT (predicted Local Distance Difference Test)
- Range: 0-100
- >90: very high confidence
- 70-90: confident
- 50-70: low confidence
- <50: should not be interpreted
- **Screening threshold: >80**

### RMSD (Root Mean Square Deviation)
- Cα RMSD between designed backbone and AlphaFold prediction
- **Screening threshold: <2.0 Å**
- <1.0 Å: near-atomic accuracy
- 1.0-2.0 Å: good agreement
- >3.0 Å: significant deviation

### i_pTM (interface predicted TM-score)
- For protein-protein complexes
- Range: 0-1
- **Screening threshold: >0.5**
- >0.8: high confidence interface

### PAE (Predicted Aligned Error)
- Per-residue-pair expected position error in Å
- **Screening threshold: <10 Å** (mean)
- Interface PAE <5 Å indicates confident binding mode

### Composite Score
Weighted sum of normalized metrics:
- Binder: pLDDT(0.30) + RMSD(0.20) + i_pTM(0.30) + MPNN(0.10) + PAE(0.10)
- Enzyme: pLDDT(0.35) + RMSD(0.30) + MPNN(0.20) + PAE(0.15)
- Monomer: pLDDT(0.50) + RMSD(0.30) + MPNN(0.10) + PAE(0.10)

---

## §4 RFdiffusion Contig Syntax

```
Unconditional: (50-200)                     # length 50-200
Binder:        [B1-70/0 10-25]              # 70aa binder, residues 10-25 at interface
Motif:         [A1-100/0 30-50/15-35]       # scaffold with motif grafted at 30-50
Symmetric:     [C3 B1-100/0]                # C3 symmetric homotrimer
```

Key parameters:
- `contigmap.contigs`: backbone specification
- `inference.num_designs`: number of backbones to generate
- `diffuser.T`: diffusion timesteps (default 50)
- `binder.hotspot_res`: target hotspot residues (comma-separated)

---

## §5 ProteinMPNN Parameters

- `sampling_temp`: 0.1 (conservative) to 0.3 (diverse)
- `num_seq_per_target`: 2-10 sequences per backbone
- `backbone_noise`: 0.02 (small noise improves diversity)
- `model_name`: v_48_020 (default), v_48_010, v_48_030

LigandMPNN adds:
- `ligand_smiles`: SMILES string for substrate-aware design
- Atom-level conditioning on non-protein molecules

---

## §6 AlphaFold Validation

- `model_preset`: monomer_ptm (single chain), multimer (complexes)
- `num_recycle`: 3 (default), higher = marginally better but slower
- Run with `--use_single_seq` for de novo designs (no MSA needed)
- For binders: run both monomer (validate folding) and multimer (validate binding)

---

## §7 Design Strategy Guidelines

### Binder Design
1. Target 50-65 residue miniproteins for best expression
2. Select hotspots on target: convex, hydrophobic, conserved
3. Generate 200+ backbones, 8 sequences each = 1600 candidates
4. Screen with strict i_pTM > 0.5, expect 5-15% pass rate
5. Top 10 designs should have diverse binding modes

### Enzyme Design
1. Identify catalytic residues and geometry from natural enzymes
2. Scaffold the active site motif onto diverse backbones
3. Use LigandMPNN for substrate-complementary sequence design
4. Relax with Rosetta/AMBER after AlphaFold
5. Expect lower success rates than binders (1-5%)

### Monomer Design
1. Sample diverse lengths (50-200 residues)
2. Use secondary structure constraints for desired fold class
3. Screen aggressively for foldability (pLDDT > 85)
4. Validate with circular dichroism or NMR for top candidates
