# L3 SOP: Binder Design Workflow

**Trigger**: User requests design of protein binder against a target.
**Tools**: design_binder
**Expected Duration**: 2-48 hours (GPU-dependent)

---

## 🔑 Quick Reference

```
User Request → Parse target + hotspots → Load binder template
→ RFdiffusion (200 backbones) → ProteinMPNN (8 seqs/backbone)
→ AlphaFold validation → Screen (pLDDT>80, RMSD<2, i_pTM>0.5)
→ Rank top 10 → Report
```

## Step 1: Task Analysis

Parse the user request for:
- Target PDB path (required)
- Target chain (default: "A")
- Hotspot residues (optional — if not provided, suggest key interface residues)
- Number of designs (default: 200)
- Binder length range (default: 50-65 for miniproteins)

**Ask the user** if:
- Target PDB path is missing
- Hotspots are not specified (offer to analyze the target structure)
- Special constraints exist (e.g., disulfide-free, specific expression system)

## Step 2: Template & Config

1. Load `binder.yaml` template
2. Override with user-specified parameters
3. Verify:
   - `binder_mode: true`
   - `aux_potential: true`
   - `num_designs ≥ 100`
   - `sampling_temperature: 0.1`

## Step 3: Backbone Generation (RFdiffusion)

```bash
# Equivalent CLI:
protein-design run binder --target <pdb> --hotspots "<chain:res,...>" --num-designs 200
```

Key parameters:
- Contig: `[B1-{length}/0 10-25]` (binder with interface region)
- Hotspot residues passed via `binder.hotspot_res`
- 50 diffusion timesteps

**Output**: `backbones/design_XXXX.pdb`

**Check**: Each PDB should have the expected chain structure.

## Step 4: Sequence Design (ProteinMPNN)

For each backbone:
- Generate 8 sequence variants at T=0.1
- Fix target chain sequence
- Output: `sequences/{design_id}_seqXX.fasta`

**Check**: MPNN scores > 0.7 indicate good sequence-structure compatibility.

## Step 5: Structure Validation (AlphaFold)

For each sequence:
1. Run monomer prediction (validate folding)
2. Run multimer prediction (validate binding, for top candidates)
3. Extract metrics: pLDDT, PAE, i_pTM, RMSD

**Optimization**: Run monomer first, then only multimer for top 20% by pLDDT.

## Step 6: Screening & Ranking

Apply thresholds:
- pLDDT > 80
- RMSD < 2.0 Å
- i_pTM > 0.5
- PAE < 10 Å

Compute composite score:
```
score = 0.30*pLDDT_norm + 0.20*RMSD_norm + 0.30*i_pTM_norm + 0.10*MPNN_norm + 0.10*PAE_norm
```

**Expected pass rate**: 5-15% of initial designs.

## Step 7: Report

Present top 10 designs with:
- Design ID, composite score, pLDDT, RMSD, i_pTM, PAE
- Sequence for top 3
- Suggested next steps: expression, SPR/BLI validation

## Failure Modes

| Symptom | Diagnosis | Fix |
|---------|-----------|-----|
| 0 designs pass | Thresholds too strict | Relax pLDDT to 70, RMSD to 3.0 |
| Low i_pTM (<0.3) | Poor interface design | Re-select hotspots, increase binder length |
| High RMSD (>4Å) | Sequence doesn't fold to backbone | Increase MPNN sampling temp to 0.2 |
| All designs similar | Not enough diversity | Increase diffusion noise, vary lengths |
