# Subagent Protocol for Protein Design

Adapted from GenericAgent's subagent delegation pattern.
Used for exploration, parallel backbone generation, and adversarial validation.

---

## §1 When to Delegate

Delegate to subagent when:
- [D] Reading >3 files or >100 lines of code
- [D] Running large batch computations (parallelizable)
- [D] Browsing external documentation
- [VERIFY] Adversarial validation (MUST use subagent)

Keep main agent context clean — delegate heavy work.

---

## §2 Exploration Subagent

**Purpose**: Discover environment state (read-only).

**Input**:
```
Role: Protein design exploration agent (READ-ONLY)
Task: Explore {target_pdb} and report key features
Probe:
1. Extract chain IDs, residue counts, sequence
2. Identify surface-exposed residues (hydrophobicity > 0)
3. Find potential binding pockets (concave regions)
4. Report any non-standard residues or ligands
Output: exploration_findings.md
Constraints: ≤10 tool calls, no file modifications
```

**Output Format**:
```markdown
## Environment
- PDB: {path}, {n} chains, {m} residues

## Key Findings
- Chain A: {n} residues, {m}% hydrophobic surface
- Potential hotspot: residues {x}-{y} (exposed, hydrophobic, conserved)

## Risks
- Disordered loop region {a}-{b}
- Multiple chains — specify target chain
```

---

## §3 Parallel Execution (Map Pattern)

For batch operations (e.g., validating 100 sequences):

```
Launch N parallel subagents, each processing batch_i:
  Subagent_i: validate sequences {i*20} to {(i+1)*20-1}
Collect results → merge → continue
```

Use when individual operations are independent and time-consuming.

---

## §4 Verification Subagent (Adversarial)

**Purpose**: Independently verify pipeline results (MANDATORY).

**Input**:
```
Role: Independent protein design verifier
Task: Adversarially verify the top designs from a pipeline run
Checks:
1. Re-extract pLDDT from predicted PDBs (verify B-factor extraction)
2. Re-compute RMSD using independent Kabsch implementation
3. Check PAE matrices for symmetry and validity
4. Verify sequence-structure consistency
5. Test metric stability with different random seeds (AlphaFold)
Output: result.md with VERDICT line
```

**VERDICT Format**:
```markdown
## Verification Results

### Check 1: pLDDT Extraction
- Design_0001: reported=85.3, verified=85.3 → PASS

### Check 2: RMSD Re-computation
- Design_0001: reported=1.42, verified=1.45 → PASS (within 0.05Å)

[...]

VERDICT: PASS
```

**Rules**:
- Every check MUST have tool call evidence (not just narrative)
- If any check FAILS, overall VERDICT is FAIL
- Main agent must NOT self-verify — confirmation bias
