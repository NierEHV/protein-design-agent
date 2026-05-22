# L3 SOP: Monomer Design Workflow

**Trigger**: User requests generation of novel protein folds.
**Tools**: design_monomer
**Expected Duration**: 1-24 hours

---

## 🔑 Quick Reference

```
User Request → Parse length + symmetry + constraints → Load monomer template
→ RFdiffusion (100 backbones, unconditional) → ProteinMPNN (4 seqs/backbone)
→ AlphaFold → Screen (pLDDT>80, RMSD<2) → Rank top 10 → Report
```

## Key Differences from Binder Design

1. **No target** — unconditional generation
2. **No i_pTM** — not applicable
3. **Fold diversity** is a goal, not just quality
4. **Symmetry support** for oligomer design

## Step 1: Task Analysis

Parse:
- Length range (default: 50-200)
- Symmetry (optional: C2, C3, D2, etc.)
- Fold class preferences (all-α, all-β, α/β, etc.)
- Number of designs (default: 100)

## Step 2: Backbone Generation

- Unconditional contig: `(50-200)` for variable length
- Fixed length: `(100-100)` for exactly 100 residues
- Symmetric: `[C3 B1-100/0]` for C3 homotrimer
- No hotspot or auxiliary potentials

## Step 3-6: Sequence through Report

Similar to binder SOP but:
- Fewer sequences per backbone (4 vs 8)
- No i_pTM screening
- Higher weight on pLDDT (0.50)
- Check for fold diversity in top designs

## Quality Assessment

- pLDDT > 85 preferred for monomer validation
- RMSD < 2.0 Å to designed backbone
- No exposed hydrophobic patches (solubility check)
- Ramachandran outliers < 2%
