# L1 — Insight Index

Minimal index of available capabilities and knowledge. LLM reads this first,
then pulls deeper content (L2/L3) only when relevant.

## Available Tools
- `design_binder` → L3_binder_design_sop.md
- `design_enzyme` → L3_enzyme_design_sop.md
- `design_monomer` → L3_monomer_design_sop.md
- `validate_design` → L3_pipeline_validation_sop.md
- `analyze_structure` → L2_domain_facts.md (metrics section)
- `list_templates` → config/templates/
- `show_config` → config/templates/

## Domain Knowledge (L2)
- Protein backbone geometry → L2_domain_facts.md §1
- Amino acid properties → L2_domain_facts.md §2
- Quality metrics (pLDDT, RMSD, PAE, i_pTM) → L2_domain_facts.md §3
- RFdiffusion contig syntax → L2_domain_facts.md §4
- ProteinMPNN parameters → L2_domain_facts.md §5
- Composite scoring → L2_domain_facts.md §6

## Task SOPs (L3)
- Binder design workflow → L3_binder_design_sop.md
- Enzyme design workflow → L3_enzyme_design_sop.md
- Monomer design workflow → L3_monomer_design_sop.md
- Pipeline validation workflow → L3_pipeline_validation_sop.md

## Subagent Protocols
- Plan → Explore → Execute → Verify cycle → subagent.md
- Exploration subagent (read-only discovery) → subagent.md §2
- Verification subagent (adversarial validation) → subagent.md §4

## External References
- RFdiffusion: https://github.com/RosettaCommons/RFdiffusion
- ProteinMPNN: https://github.com/dauparas/ProteinMPNN
- LigandMPNN: https://github.com/dauparas/LigandMPNN
- AlphaFold3: https://github.com/google-deepmind/alphafold3
- ColabDesign: https://github.com/sokrypton/ColabDesign
- BindCraft: https://github.com/martinpacesa/BindCraft
