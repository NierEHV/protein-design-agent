"""Comprehensive test suite for Protein Design Agent."""

import os
import sys
import traceback
from pathlib import Path

passed = 0
failed = 0
errors = []


def test(name):
    """Decorator to run a test function and record result."""
    def decorator(fn):
        global passed, failed
        try:
            fn()
            passed += 1
            print(f"  PASS: {name}")
        except Exception:
            failed += 1
            msg = traceback.format_exc()
            errors.append((name, msg))
            print(f"  FAIL: {name}")
            print(f"    {traceback.format_exc(limit=1).split(chr(10))[-2].strip()}")
    return decorator


os.makedirs("test_output", exist_ok=True)

# ----------------------------------------------------------------------
# 1. Imports
# ----------------------------------------------------------------------

@test("SDK imports cleanly")
def _():
    from protein_design import ProteinDesignSDK, DesignConfig, DesignType
    from protein_design.core.types import (
        DesignTask, Backbone, SequenceDesign,
        ValidationResult, CompositeScore, PipelineResult,
    )
    from protein_design.core.exceptions import (
        ProteinDesignError, ConfigError, ToolNotFoundError, PDBSyntaxError,
    )


# ----------------------------------------------------------------------
# 2. Config
# ----------------------------------------------------------------------

@test("Config types instantiate")
def _():
    from protein_design.core.config import (
        DesignConfig, RFdiffusionConfig, ProteinMPNNConfig,
        AlphaFoldConfig, ScreeningConfig,
    )
    cfg = DesignConfig()
    assert cfg.max_iterations == 3
    assert cfg.rfdiffusion.num_designs == 100
    assert cfg.alphafold.num_recycle == 3


@test("Config from_template for all 3 templates")
def _():
    from protein_design.core.config import DesignConfig
    for t in ("binder", "enzyme", "monomer"):
        cfg = DesignConfig.from_template(t)
        assert cfg.design_type == t
        d = cfg.to_dict()
        assert d, f"to_dict returned empty for {t}"


@test("Config save/load roundtrip")
def _():
    from protein_design.core.config import DesignConfig
    cfg = DesignConfig.from_template("binder")
    cfg.save("test_output/config_test.yaml")
    loaded = DesignConfig.load("test_output/config_test.yaml")
    assert loaded.design_type == "binder"
    assert loaded.rfdiffusion.num_designs == cfg.rfdiffusion.num_designs


# ----------------------------------------------------------------------
# 3. Domain types
# ----------------------------------------------------------------------

@test("DesignTask creation")
def _():
    from protein_design.core.types import DesignTask
    from protein_design.core.constants import DesignType
    task = DesignTask(
        design_type=DesignType.BINDER,
        target_pdb=Path("test.pdb"),
        hotspot_residues=["A:12", "A:45"],
        num_designs=100,
        length_range=(50, 65),
    )
    assert task.design_type == DesignType.BINDER
    assert task.num_designs == 100
    assert task.length_range == (50, 65)


@test("List templates")
def _():
    from protein_design.config import list_templates
    templates = list_templates()
    assert "binder" in templates
    assert "enzyme" in templates
    assert "monomer" in templates


# ----------------------------------------------------------------------
# 4. PDB utilities
# ----------------------------------------------------------------------

@test("PDB utils: read/write/chain/sequence/residues")
def _():
    from protein_design.utils.pdb_utils import (
        read_pdb, write_pdb, extract_chains, extract_sequence,
        extract_ca_coords, count_residues, pdb_to_fasta,
    )
    atoms = []
    for i in range(10):
        atoms.append({
            "record_type": "ATOM", "atom_number": str(i + 1),
            "atom_name": " CA ", "alt_loc": "",
            "residue_name": "ALA", "chain_id": "A",
            "residue_number": str(i + 1), "insertion_code": "",
            "x": str(i * 3.8), "y": "0.000", "z": "0.000",
            "occupancy": "1.00", "bfactor": "50.00", "element": "C",
        })
    path = "test_output/test.pdb"
    write_pdb(path, atoms)
    assert os.path.exists(path)

    chains = extract_chains(path)
    assert "A" in chains

    seq = extract_sequence(path)
    assert seq == "AAAAAAAAAA", f"Expected A*10, got {seq}"

    assert count_residues(path) == 10

    fasta = pdb_to_fasta(path)
    assert "Chain_A" in fasta

    written = read_pdb(path)
    assert len(written) == 10


# ----------------------------------------------------------------------
# 5. Sequence utilities
# ----------------------------------------------------------------------

@test("Sequence utils: validation, properties")
def _():
    from protein_design.utils.sequence_utils import (
        validate_sequence, compute_hydrophobicity, compute_charge,
        compute_molecular_weight, amino_acid_composition, predict_solubility,
        compute_sequence_identity,
    )
    seq = "MKFLILFNILV"
    assert validate_sequence(seq)
    assert not validate_sequence("MKFZ")
    assert len(compute_hydrophobicity(seq)) == len(seq)
    assert isinstance(compute_charge(seq), float)
    assert compute_molecular_weight(seq) > 0
    comp = amino_acid_composition(seq)
    assert abs(sum(comp.values()) - 1.0) < 0.001
    sol = predict_solubility(seq)
    assert 0 <= sol <= 1, f"solubility out of range: {sol}"
    assert compute_sequence_identity("AAAA", "AAAB") == 0.75


# ----------------------------------------------------------------------
# 6. StructureAnalyzer
# ----------------------------------------------------------------------

@test("StructureAnalyzer: normalize_score")
def _():
    from protein_design.tools.analysis import StructureAnalyzer
    a = StructureAnalyzer()
    assert a.normalize_score(90, "plddt") > 0.8
    assert a.normalize_score(1.0, "rmsd", invert=True) > 0.8
    assert a.normalize_score(0.8, "i_ptm") >= 0.8


# ----------------------------------------------------------------------
# 7. Exceptions
# ----------------------------------------------------------------------

@test("Exception hierarchy: all subclasses have exit_code")
def _():
    from protein_design.core.exceptions import (
        ProteinDesignError, ConfigError, ToolNotFoundError, ToolExecutionError,
        GPUError, PipelineError, ValidationError, PDBSyntaxError, SequenceError,
    )
    for cls in [ConfigError, ToolNotFoundError, ToolExecutionError, GPUError,
                PipelineError, ValidationError, PDBSyntaxError, SequenceError]:
        e = cls("test")
        assert hasattr(e, "exit_code"), f"{cls.__name__} missing exit_code"

    try:
        raise PDBSyntaxError("bad.pdb", "corrupt header")
    except ProteinDesignError:
        pass  # parent catch works


# ----------------------------------------------------------------------
# 8. Pipeline engine
# ----------------------------------------------------------------------

@test("Pipeline engine: DAG execution")
def _():
    from protein_design.pipeline.engine import Pipeline

    p = Pipeline(name="test")
    ctx_in = {}

    def stage_a(ctx):
        ctx["a"] = 1
        return "A"

    def stage_b(ctx):
        ctx["b"] = ctx["a"] + 1
        return "B"

    p.add_stage("a", stage_a)
    p.add_stage("b", stage_b, depends_on=["a"])
    p.resolve()

    ctx_out = p.run(context=ctx_in)
    assert ctx_out["a_result"] == "A"
    assert ctx_out["b_result"] == "B"
    assert ctx_out["a"] == 1
    assert ctx_out["b"] == 2


@test("Pipeline engine: cycle detection")
def _():
    from protein_design.pipeline.engine import Pipeline
    from protein_design.core.exceptions import PipelineCycleError

    p = Pipeline(name="cycle_test")
    p.add_stage("a", lambda ctx: "A")
    p.add_stage("b", lambda ctx: "B", depends_on=["a"])
    p.add_stage("c", lambda ctx: "C", depends_on=["b"])
    p.add_stage("a", lambda ctx: "A2", depends_on=["c"])  # overwrites, creates cycle

    try:
        p.resolve()
        assert False, "Should have raised PipelineCycleError"
    except PipelineCycleError:
        pass


# ----------------------------------------------------------------------
# 9. Pipeline state
# ----------------------------------------------------------------------

@test("PipelineState: save/load checkpoint")
def _():
    from protein_design.pipeline.state import PipelineState
    from protein_design.core.types import DesignTask
    from protein_design.core.constants import DesignType

    task = DesignTask(design_type=DesignType.MONOMER, num_designs=42)
    state = PipelineState(task=task, config_hash="abc123", iteration=2)
    state.save("test_output/pipeline_state.json")

    loaded = PipelineState.load("test_output/pipeline_state.json")
    assert loaded.task.num_designs == 42
    assert loaded.iteration == 2


# ----------------------------------------------------------------------
# 10. Tool wrappers (dry run)
# ----------------------------------------------------------------------

@test("RFdiffusionWrapper dry run: generates synthetic PDBs")
def _():
    from protein_design.tools.rfdiffusion import RFdiffusionWrapper
    from protein_design.core.types import DesignTask
    from protein_design.core.config import RFdiffusionConfig
    from protein_design.core.constants import DesignType

    w = RFdiffusionWrapper()
    task = DesignTask(design_type=DesignType.MONOMER, num_designs=5, length_range=(50, 80))
    backbones = w.run_dry(task, RFdiffusionConfig(num_designs=5), "test_output/rf_test")

    assert len(backbones) == 5
    for bb in backbones:
        assert bb.design_id.startswith("design_")
        assert os.path.exists(bb.pdb_path)


@test("ProteinMPNNWrapper dry run: generates sequences")
def _():
    from protein_design.tools.proteinmpnn import ProteinMPNNWrapper
    from protein_design.core.types import Backbone
    from protein_design.core.config import ProteinMPNNConfig

    w = ProteinMPNNWrapper()
    backbone = Backbone(
        design_id="test_01",
        pdb_path=Path("test_output/rf_test/design_0000.pdb"),
            )
    designs = w.run_dry([backbone], ProteinMPNNConfig(num_sequences_per_backbone=3), "test_output/mpnn_test")

    assert len(designs) == 3
    for sd in designs:
        assert len(sd.sequence) > 0
        assert 0 <= sd.mpnn_score <= 1


@test("AlphaFoldWrapper dry run: generates validation results")
def _():
    from protein_design.tools.alphafold import AlphaFoldWrapper
    from protein_design.core.types import SequenceDesign, Backbone
    from protein_design.core.config import AlphaFoldConfig

    w = AlphaFoldWrapper()
    sd = SequenceDesign(
        backbone=Backbone(design_id="t1", pdb_path=Path("test_output/rf_test/design_0000.pdb"), ),
        sequence="MKFLILFNILV",
        fasta_path=Path("test_output/mpnn_test/test.fa"),
        mpnn_score=0.85, temperature=0.1, seq_index=0,
    )
    results = w.run_dry([sd], AlphaFoldConfig(), "test_output/af_test")

    assert len(results) == 1
    r = results[0]
    assert 0 <= r.plddt <= 100
    assert r.rmsd >= 0


# ----------------------------------------------------------------------
# 11. Agents
# ----------------------------------------------------------------------

@test("BackboneAgent: executes dry run")
def _():
    from protein_design.agents.backbone_agent import BackboneAgent
    from protein_design.core.types import DesignTask
    from protein_design.core.config import RFdiffusionConfig
    from protein_design.core.constants import DesignType

    agent = BackboneAgent()
    backbones = agent.execute(
        DesignTask(design_type=DesignType.MONOMER, num_designs=3),
        RFdiffusionConfig(num_designs=3),
        output_dir="test_output/agent_bb",
        dry_run=True,
    )
    assert len(backbones) == 3


@test("SequenceAgent: executes dry run")
def _():
    from protein_design.agents.sequence_agent import SequenceAgent
    from protein_design.core.types import Backbone
    from protein_design.core.config import ProteinMPNNConfig

    agent = SequenceAgent()
    backbones = [
        Backbone(design_id=f"d{i}", pdb_path=Path(f"test_output/agent_bb/design_000{i}.pdb"), )
        for i in range(2)
    ]
    designs = agent.execute(
        backbones,
        ProteinMPNNConfig(num_sequences_per_backbone=2),
        output_dir="test_output/agent_seq",
        dry_run=True,
    )
    assert len(designs) == 4


@test("ValidationAgent: executes dry run")
def _():
    from protein_design.agents.validation_agent import ValidationAgent
    from protein_design.core.types import SequenceDesign, Backbone
    from protein_design.core.config import AlphaFoldConfig

    agent = ValidationAgent()
    sds = [
        SequenceDesign(
            backbone=Backbone(design_id=f"d{i}", pdb_path=Path(f"test_output/agent_bb/design_000{i}.pdb"), ),
            sequence="AAAA",
            fasta_path=Path(f"test_output/agent_val/d{i}.fa"),
            mpnn_score=0.9, temperature=0.1, seq_index=0,
        )
        for i in range(2)
    ]
    results = agent.execute(sds, AlphaFoldConfig(), output_dir="test_output/agent_val", dry_run=True)
    assert len(results) == 2
    for r in results:
        assert 0 <= r.plddt <= 100


@test("ScreeningAgent: filters and ranks")
def _():
    from protein_design.agents.screening_agent import ScreeningAgent
    from protein_design.core.types import SequenceDesign, ValidationResult, Backbone
    from protein_design.core.config import ScreeningConfig

    agent = ScreeningAgent()
    results = []
    for i in range(5):
        sd = SequenceDesign(
            backbone=Backbone(design_id=f"d{i}", pdb_path=Path("t.pdb"), ),
            sequence="A" * 60, fasta_path=Path(f"d{i}.fa"), mpnn_score=0.9, temperature=0.1, seq_index=0,
        )
        results.append(ValidationResult(
            sequence_design=sd,
            predicted_pdb=Path(f"d{i}.pdb"),
            plddt=90 - i * 5,
            rmsd=i * 0.5,
            i_ptm=0.8 - i * 0.1,
            pae=5 + i * 2,
        ))

    config = ScreeningConfig(min_plddt=75, max_rmsd=2.5, min_i_ptm=0.4, top_n=10)
    passed, rejected = agent.execute(results, config)
    assert len(passed) + len(rejected) == 5
    # First 3 should pass (pLDDT 90, 85, 80 > 75 and RMSD 0, 0.5, 1.0 < 2.5)
    assert len(passed) >= 2


# ----------------------------------------------------------------------
# 12. Pipeline steps
# ----------------------------------------------------------------------

@test("Pipeline steps: full chain backbone->sequence->validation->screening")
def _():
    from protein_design.pipeline.steps import (
        make_backbone_stage, make_sequence_stage,
        make_validation_stage, make_screening_stage, make_loopback_rule,
    )
    from protein_design.agents.backbone_agent import BackboneAgent
    from protein_design.agents.sequence_agent import SequenceAgent
    from protein_design.agents.validation_agent import ValidationAgent
    from protein_design.agents.screening_agent import ScreeningAgent
    from protein_design.core.config import (
        RFdiffusionConfig, ProteinMPNNConfig,
        AlphaFoldConfig, ScreeningConfig,
    )
    from protein_design.core.types import DesignTask
    from protein_design.core.constants import DesignType

    bb = make_backbone_stage(BackboneAgent(), RFdiffusionConfig(num_designs=5), dry_run=True)
    ctx = {
        "task": DesignTask(design_type=DesignType.MONOMER, num_designs=5),
        "output_dir": "test_output/steps_test",
    }

    backbones = bb(ctx)
    assert len(backbones) == 5
    ctx["backbone_result"] = backbones

    seq = make_sequence_stage(SequenceAgent(), ProteinMPNNConfig(num_sequences_per_backbone=2), dry_run=True)
    designs = seq(ctx)
    assert len(designs) == 10
    ctx["sequence_result"] = designs

    val = make_validation_stage(ValidationAgent(), AlphaFoldConfig(), dry_run=True)
    results = val(ctx)
    assert len(results) == 10
    ctx["validation_result"] = results

    scr = make_screening_stage(ScreeningAgent(), ScreeningConfig(top_n=10))
    passed = scr(ctx)
    assert len(passed) > 0
    assert ctx["screening_all"]

    lb = make_loopback_rule(min_designs=100, max_iterations=3)
    assert lb is not None


# ----------------------------------------------------------------------
# 13. Orchestrator
# ----------------------------------------------------------------------

@test("Orchestrator: dry run end-to-end")
def _():
    from protein_design.agents.orchestrator import PipelineOrchestrator

    orch = PipelineOrchestrator()
    result = orch.run_from_request(
        "Design 10 de novo monomer proteins",
        template="monomer",
        output_dir="test_output/orch_test",
        dry_run=True,
    )
    assert result.passed_designs
    assert result.total_backbones > 0
    assert result.total_sequences > 0
    assert result.total_validated > 0
    assert "Protein Design Report" in result.report


@test("Orchestrator: keyword-based task parsing")
def _():
    from protein_design.agents.orchestrator import PipelineOrchestrator

    orch = PipelineOrchestrator()

    task = orch.analyze_task("Design a binder for spike RBD with 50 designs")
    assert task.design_type.value == "binder", task.design_type.value
    assert task.num_designs == 50

    task = orch.analyze_task("Create an enzyme with 150 designs, length 100-300")
    assert task.design_type.value == "enzyme", task.design_type.value
    assert task.num_designs == 150

    task = orch.analyze_task("Generate some proteins")
    assert task.design_type.value == "monomer", task.design_type.value
    assert task.num_designs == 100


@test("Orchestrator: report synthesis")
def _():
    from protein_design.agents.orchestrator import PipelineOrchestrator
    from protein_design.core.types import (
        CompositeScore, SequenceDesign, ValidationResult, Backbone, DesignTask,
    )
    from protein_design.core.constants import DesignType

    orch = PipelineOrchestrator()
    sd = SequenceDesign(
        backbone=Backbone(design_id="test_01", pdb_path=Path("t.pdb")),
        sequence="MKFLILF",
        fasta_path=Path("t.fa"),
        mpnn_score=0.9, temperature=0.1, seq_index=0,
    )
    val = ValidationResult(sequence_design=sd, predicted_pdb=Path("t.pdb"), plddt=90, rmsd=1.0, i_ptm=0.8, pae=5.0)
    cs = CompositeScore(sequence_design=sd, validation=val, total_score=0.92, rank=1)
    task = DesignTask(design_type=DesignType.MONOMER, description="test")

    report = orch.synthesize_report([cs], task, Path("test_output"))
    assert "Protein Design Report" in report
    assert "test_01" in report


# ----------------------------------------------------------------------
# 14. SDK
# ----------------------------------------------------------------------

@test("SDK: monomer design dry run")
def _():
    from protein_design import ProteinDesignSDK
    sdk = ProteinDesignSDK(workspace="test_output/sdk_test")
    result = sdk.design.monomer(num_designs=6, dry_run=True)
    assert result.passed_designs
    assert result.total_backbones == 6


@test("SDK: analyze module")
def _():
    from protein_design import ProteinDesignSDK
    import glob
    pdbs = glob.glob("test_output/rf_test/*.pdb")
    if not pdbs:
        print("  (skip: no test PDBs from RFdiffusion dry run)")
        return
    sdk = ProteinDesignSDK()
    info = sdk.analyze.pdb(pdbs[0])
    assert "chains" in info
    assert "mean_plddt" in info


@test("SDK: tools check_all")
def _():
    from protein_design import ProteinDesignSDK
    sdk = ProteinDesignSDK()
    avail = sdk.tools.check_all()
    assert set(avail.keys()) == {"rfdiffusion", "proteinmpnn", "alphafold"}


@test("SDK: config view")
def _():
    from protein_design import ProteinDesignSDK
    sdk = ProteinDesignSDK()
    templates = sdk.config_mgr.templates()
    assert "binder" in templates
    cfg = sdk.config_mgr.show("monomer")
    assert "rfdiffusion" in cfg


# ----------------------------------------------------------------------
# 15. Click CLI
# ----------------------------------------------------------------------

@test("CLI: root help shows all command groups")
def _():
    from click.testing import CliRunner
    from protein_design.cli import main

    result = CliRunner().invoke(main, ["--help"])
    assert result.exit_code == 0
    for cmd in ("run", "analyze", "validate", "config", "scaffold", "serve"):
        assert cmd in result.output, f"Missing command: {cmd}"


@test("CLI: config templates")
def _():
    from click.testing import CliRunner
    from protein_design.cli import main

    result = CliRunner().invoke(main, ["config", "templates"])
    assert result.exit_code == 0
    for t in ("binder", "enzyme", "monomer"):
        assert t in result.output, f"Missing template: {t}"


@test("CLI: config show")
def _():
    from click.testing import CliRunner
    from protein_design.cli import main

    result = CliRunner().invoke(main, ["config", "show", "-t", "binder"])
    assert result.exit_code == 0


@test("CLI: scaffold")
def _():
    from click.testing import CliRunner
    from protein_design.cli import main
    import shutil

    path = "test_output/cli_scaffold"
    if os.path.exists(path):
        shutil.rmtree(path)

    result = CliRunner().invoke(main, ["scaffold", "binder", "-n", "cli_scaffold", "-b", "test_output"])
    assert result.exit_code == 0
    assert os.path.exists("test_output/cli_scaffold/config.yaml")
    assert os.path.exists("test_output/cli_scaffold/backbones")


@test("CLI: run monomer --dry-run")
def _():
    from click.testing import CliRunner
    from protein_design.cli import main

    result = CliRunner().invoke(main, [
        "run", "monomer",
        "--num-designs", "5",
        "--dry-run",
        "--output-dir", "test_output/cli_run",
    ])
    assert result.exit_code == 0, f"Exit code {result.exit_code}: {result.output[-500:]}"
    assert "Pipeline Complete" in result.output


@test("CLI: analyze PDB")
def _():
    from click.testing import CliRunner
    from protein_design.cli import main
    import glob

    pdbs = glob.glob("test_output/rf_test/*.pdb")
    if not pdbs:
        print("  (skip: no test PDBs)")
        return

    result = CliRunner().invoke(main, ["analyze", pdbs[0]])
    assert result.exit_code == 0
    assert "Chains" in result.output


# ----------------------------------------------------------------------
# 16. Edge cases
# ----------------------------------------------------------------------

@test("Edge case: empty sequence")
def _():
    from protein_design.utils.sequence_utils import (
        compute_molecular_weight, predict_solubility,
        amino_acid_composition, validate_sequence,
    )
    assert compute_molecular_weight("") == 0.0
    assert predict_solubility("") == 0.5
    assert amino_acid_composition("") == {}
    assert validate_sequence("")


@test("Edge case: zero-length config")
def _():
    from protein_design.core.config import DesignConfig

    cfg = DesignConfig()
    cfg.rfdiffusion.num_designs = 0
    d = cfg.to_dict()
    assert d["rfdiffusion"]["num_designs"] == 0


@test("Edge case: mismatched sequence identity lengths")
def _():
    from protein_design.utils.sequence_utils import compute_sequence_identity
    assert compute_sequence_identity("AAA", "AAAAAA") == 1.0  # truncated to min
    assert compute_sequence_identity("AAA", "BBB") == 0.0


@test("Edge case: invalid FASTA path")
def _():
    from protein_design.utils.sequence_utils import read_fasta
    try:
        read_fasta(Path("nonexistent.fa"))
        assert False, "Should raise"
    except FileNotFoundError:
        pass


# ----------------------------------------------------------------------
# 17. ToolWrapper base
# ----------------------------------------------------------------------

@test("ToolWrapper ABC requires run/run_dry/check_available/get_version")
def _():
    from protein_design.tools.base import ToolWrapper

    class DummyTool(ToolWrapper):
        def run(self, *a, **kw):
            pass
        def run_dry(self, *a, **kw):
            pass
        def check_available(self, install_dir=""):
            return True
        def get_version(self):
            return "1.0"

    w = DummyTool()
    assert w.check_available()
    assert w.get_version() == "1.0"


# ----------------------------------------------------------------------
# Summary
# ----------------------------------------------------------------------

print()
print("=" * 56)
print(f"  Results: {passed} passed, {failed} failed, {passed + failed} total")
print("=" * 56)

if errors:
    print("\nFailures:")
    for name, msg in errors:
        print(f"\n--- {name} ---")
        print(msg)

sys.exit(0 if failed == 0 else 1)
