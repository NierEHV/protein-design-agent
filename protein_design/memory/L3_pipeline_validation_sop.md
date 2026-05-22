# L3 SOP: Pipeline Validation & Quality Control

**Trigger**: After pipeline execution, before presenting results to user.
**Tools**: validate_design, analyze_structure

---

## Verification Checklist

### Per-Design Checks
- [ ] PDB file exists and is parseable
- [ ] Sequence length matches backbone residue count
- [ ] pLDDT per-residue has no contiguous stretches <50
- [ ] RMSD computed against correct backbone reference
- [ ] PAE matrix exists and is symmetric
- [ ] i_pTM computed for binder designs

### Batch-Level Checks
- [ ] Pass rate is within expected range (5-15% for binders, 1-5% for enzymes)
- [ ] Top 5 designs have diverse sequences (<80% identity)
- [ ] Top designs have diverse binding modes (for binders)
- [ ] No systematic failure (e.g., ALL designs fail on RMSD)

### Adversarial Validation
Run `validate_design` on top 5 designs with fresh AlphaFold settings:
- Different random seed
- Increased num_recycle (5 vs 3)
- Check metric stability (±5 pLDDT, ±0.5Å RMSD)

If metrics are unstable, flag design as "requires experimental validation."

## Common Issues & Fixes

| Issue | Cause | Fix |
|-------|-------|-----|
| All pLDDT < 70 | Poor backbone design | Regenerate with different length range |
| High RMSD but good pLDDT | Sequence folding differently | Accept if pLDDT > 85 (alternative fold) |
| Low i_pTM despite good pLDDT | Binder not interfacing | Adjust hotspot selection, increase interface area |
| Metrics unstable across seeds | Marginal design | Flag for experimental screening, not structural prediction |

## Output Format

```markdown
## Validation Report

### Batch Statistics
- Total validated: N
- Passed: N (X%)
- Mean pLDDT: X.X ± X.X
- Mean RMSD: X.XX ± X.XX Å

### Top Design Quality
- pLDDT > 90: N designs
- RMSD < 1.0 Å: N designs
- i_pTM > 0.7: N designs

### Stability Check
- All top 5 stable across seeds: YES/NO
- Flagged for caution: [list design IDs]
```
