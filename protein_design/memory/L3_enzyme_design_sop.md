# L3 SOP: Enzyme Design Workflow

**Trigger**: User requests design of a de novo enzyme.
**Tools**: design_enzyme
**Expected Duration**: 4-72 hours (GPU-dependent, more complex than binders)

---

## 🔑 Quick Reference

```
User Request → Parse active site + substrate → Load enzyme template
→ RFdiffusion (300 backbones, motif scaffolding)
→ LigandMPNN (6 seqs/backbone, ligand-aware)
→ AlphaFold + Rosetta Relax → Screen
→ Rank top 10 → Report
```

## Key Differences from Binder Design

1. **Motif scaffolding** instead of binder mode — place catalytic residues precisely
2. **LigandMPNN** instead of ProteinMPNN — substrate-aware sequence design
3. **Rosetta/AMBER relaxation** — active site geometry refinement
4. **Lower success rate** — expect 1-5% pass rate at screening

## Step 1: Active Site Specification

Must define:
- Catalytic residue identities and geometries
- Substrate/product SMILES
- Desired reaction type
- Known natural enzyme templates (optional, for motif extraction)

## Step 2: Backbone Generation

- Use motif scaffolding mode (not binder mode)
- 300+ backbones recommended (lower success rate)
- Constrain active site geometry tightly
- May use RFdiffusion2 for atomic-resolution scaffolding

## Step 3: Sequence Design

- Use LigandMPNN with substrate SMILES
- 6 sequences per backbone at T=0.15
- Fix catalytic residues
- Design substrate-binding pocket residues

## Step 4-7: Validation through Report

Same flow as binder SOP, but:
- Weight RMSD more heavily (active site accuracy critical)
- Include Rosetta energy scores
- Add ligand docking validation (optional)
