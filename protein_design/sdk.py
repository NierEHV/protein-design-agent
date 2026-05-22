from __future__ import annotations
"""Python SDK for programmatic protein design.

Provides a clean, lazy-initialized API for Jupyter notebooks and scripts.

Usage:
    from protein_design import ProteinDesignSDK

    sdk = ProteinDesignSDK()

    # Quick binder design
    designs = sdk.design.binder(
        target_pdb="spike_rbd.pdb",
        hotspots=["A:12", "A:45"],
        num_designs=100,
    )

    # Analyze a structure
    result = sdk.analyze.pdb("output/design_001.pdb", reference="backbone.pdb")

    # Direct tool access
    backbones = sdk.tools.rfdiffusion.run_dry(task, config, output_dir)

    # Configuration
    sdk.config.show("binder")
    sdk.config.save("my_config.yaml")
"""


from pathlib import Path
from typing import Any, Optional

from .agents.backbone_agent import BackboneAgent
from .agents.orchestrator import PipelineOrchestrator
from .agents.screening_agent import ScreeningAgent
from .agents.sequence_agent import SequenceAgent
from .agents.validation_agent import ValidationAgent
from .config import list_templates
from .core.config import DesignConfig
from .core.constants import DesignType
from .core.types import (
    Backbone,
    CompositeScore,
    DesignTask,
    PipelineResult,
    SequenceDesign,
    ValidationResult,
)
from .tools.alphafold import AlphaFoldWrapper
from .tools.analysis import StructureAnalyzer
from .tools.proteinmpnn import ProteinMPNNWrapper
from .tools.rfdiffusion import RFdiffusionWrapper


class ProteinDesignSDK:
    """Programmatic interface for the Protein Design Agent.

    All sub-modules are lazy-initialized on first access.

    Usage:
        sdk = ProteinDesignSDK()
        designs = sdk.design.binder(target_pdb="spike.pdb")
    """

    def __init__(
        self,
        config_path: Optional[Path] = None,
        workspace: str = "./design_output",
        llm_api_key: Optional[str] = None,
        llm_base_url: Optional[str] = None,
    ):
        self.config = DesignConfig.load(config_path) if config_path else DesignConfig()
        self.workspace = Path(workspace)
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.llm_api_key = llm_api_key
        self.llm_base_url = llm_base_url

        # Lazy sub-modules
        self._design: Optional[DesignModule] = None
        self._analyze: Optional[AnalyzeModule] = None
        self._tools: Optional[ToolsModule] = None
        self._config: Optional[ConfigModule] = None

    # ------------------------------------------------------------------
    # Sub-module properties (lazy)
    # ------------------------------------------------------------------

    @property
    def design(self) -> "DesignModule":
        if self._design is None:
            self._design = DesignModule(self)
        return self._design

    @property
    def analyze(self) -> "AnalyzeModule":
        if self._analyze is None:
            self._analyze = AnalyzeModule(self)
        return self._analyze

    @property
    def tools(self) -> "ToolsModule":
        if self._tools is None:
            self._tools = ToolsModule(self)
        return self._tools

    @property
    def config_mgr(self) -> "ConfigModule":
        if self._config is None:
            self._config = ConfigModule(self)
        return self._config


# ---------------------------------------------------------------------------
# Design Module
# ---------------------------------------------------------------------------

class DesignModule:
    """High-level design API for different protein design tasks."""

    def __init__(self, sdk: ProteinDesignSDK):
        self.sdk = sdk
        self._orchestrator: Optional[PipelineOrchestrator] = None

    @property
    def orchestrator(self) -> PipelineOrchestrator:
        if self._orchestrator is None:
            llm_client = self._build_llm_client()
            self._orchestrator = PipelineOrchestrator(llm_client=llm_client)
        return self._orchestrator

    def binder(
        self,
        target_pdb: str,
        hotspots: Optional[list[str]] = None,
        target_chain: str = "A",
        num_designs: int = 200,
        length_range: tuple[int, int] = (50, 65),
        dry_run: bool = False,
        **kwargs,
    ) -> PipelineResult:
        """Design a de novo protein binder against a target.

        Args:
            target_pdb: Path to target protein PDB file.
            hotspots: List of hotspot residues, e.g. ['A:12', 'A:45'].
            target_chain: Target chain ID.
            num_designs: Number of backbones to generate.
            length_range: (min, max) binder length.
            dry_run: If True, generate synthetic data (no GPU needed).

        Returns:
            PipelineResult with ranked CompositeScore list.
        """
        task = DesignTask(
            design_type=DesignType.BINDER,
            target_pdb=Path(target_pdb),
            target_chain=target_chain,
            hotspot_residues=hotspots,
            num_designs=num_designs,
            length_range=length_range,
            description=f"Binder design against {Path(target_pdb).stem}",
        )

        config = DesignConfig.from_template("binder")
        config.rfdiffusion.num_designs = num_designs
        config.apply_screening_weights("binder")

        output_dir = self.sdk.workspace / "binder_design"
        return self.orchestrator.run(task, config, output_dir, dry_run=dry_run)

    def enzyme(
        self,
        target_pdb: str,
        ligand_smiles: Optional[str] = None,
        num_designs: int = 300,
        dry_run: bool = False,
        **kwargs,
    ) -> PipelineResult:
        """Design a de novo enzyme with a functional active site.

        Args:
            target_pdb: Path to target/motif PDB.
            ligand_smiles: SMILES string of the substrate.
            num_designs: Number of backbones.
            dry_run: Mock mode.

        Returns:
            PipelineResult.
        """
        task = DesignTask(
            design_type=DesignType.ENZYME,
            target_pdb=Path(target_pdb),
            ligand_smiles=ligand_smiles,
            num_designs=num_designs,
            description=f"Enzyme design: {Path(target_pdb).stem}",
        )

        config = DesignConfig.from_template("enzyme")
        config.rfdiffusion.num_designs = num_designs
        config.proteinmpnn.use_ligand_mpnn = ligand_smiles is not None
        config.apply_screening_weights("enzyme")

        output_dir = self.sdk.workspace / "enzyme_design"
        return self.orchestrator.run(task, config, output_dir, dry_run=dry_run)

    def monomer(
        self,
        num_designs: int = 100,
        length_range: tuple[int, int] = (50, 200),
        symmetry: Optional[str] = None,
        dry_run: bool = False,
        **kwargs,
    ) -> PipelineResult:
        """Generate novel de novo protein folds.

        Args:
            num_designs: Number of backbones.
            length_range: (min, max) protein length.
            symmetry: Optional symmetry group ('C3', 'D2', etc.).
            dry_run: Mock mode.

        Returns:
            PipelineResult.
        """
        task = DesignTask(
            design_type=DesignType.MONOMER,
            num_designs=num_designs,
            length_range=length_range,
            symmetry=symmetry,
            description="De novo monomer design",
        )

        config = DesignConfig.from_template("monomer")
        config.rfdiffusion.num_designs = num_designs
        config.rfdiffusion.symmetry = symmetry
        config.apply_screening_weights("monomer")

        output_dir = self.sdk.workspace / "monomer_design"
        return self.orchestrator.run(task, config, output_dir, dry_run=dry_run)

    def from_request(self, user_request: str, dry_run: bool = False) -> PipelineResult:
        """Parse a natural language request and run the appropriate pipeline."""
        return self.orchestrator.run_from_request(
            user_request,
            dry_run=dry_run,
        )

    def _build_llm_client(self):
        """Build an LLM client if API key is available."""
        if not self.sdk.llm_api_key:
            return None
        try:
            from openai import OpenAI
            return OpenAI(
                api_key=self.sdk.llm_api_key,
                base_url=self.sdk.llm_base_url or "https://api.openai.com/v1",
            )
        except ImportError:
            return None


# ---------------------------------------------------------------------------
# Analyze Module
# ---------------------------------------------------------------------------

class AnalyzeModule:
    """Structure analysis and validation API."""

    def __init__(self, sdk: ProteinDesignSDK):
        self.sdk = sdk
        self._analyzer = StructureAnalyzer()

    def pdb(
        self,
        pdb_path: str,
        reference: Optional[str] = None,
    ) -> dict[str, Any]:
        """Analyze a PDB structure and return all metrics.

        Args:
            pdb_path: Path to the PDB to analyze.
            reference: Optional reference PDB for RMSD/TM-score.

        Returns:
            Dict with keys: pdb, chains, n_residues, plddt, plddt_per_residue,
            rmsd (if reference), tm_score (if reference).
        """
        from .utils.pdb_utils import count_residues, extract_chains

        pdb = Path(pdb_path)
        chains = extract_chains(pdb)
        n_res = count_residues(pdb)
        plddt, plddt_per = self._analyzer.extract_plddt(pdb)

        result: dict[str, Any] = {
            "pdb": str(pdb),
            "chains": chains,
            "n_residues": n_res,
            "mean_plddt": plddt,
            "plddt_per_residue": plddt_per,
            "n_low_confidence": sum(1 for v in plddt_per if v < 50),
            "n_high_confidence": sum(1 for v in plddt_per if v >= 90),
        }

        if reference:
            ref = Path(reference)
            if ref.exists():
                result["rmsd"] = self._analyzer.compute_rmsd(pdb, ref)
                result["tm_score"] = self._analyzer.compute_tm_score(pdb, ref)

        return result

    def rmsd(self, pdb1: str, pdb2: str) -> float:
        """Compute Cα RMSD between two PDB files."""
        return self._analyzer.compute_rmsd(Path(pdb1), Path(pdb2))

    def tm_score(self, pdb1: str, pdb2: str) -> float:
        """Compute TM-score between two PDB files."""
        return self._analyzer.compute_tm_score(Path(pdb1), Path(pdb2))

    def rank(
        self,
        results: list[ValidationResult],
        weights: Optional[dict[str, float]] = None,
        top_n: int = 10,
    ) -> list[CompositeScore]:
        """Rank validation results by composite score."""
        from .core.config import ScreeningConfig
        config = ScreeningConfig(top_n=top_n)
        if weights:
            config.score_weights = weights
        agent = ScreeningAgent()
        passed, rejected = agent.execute(results, config)
        return passed


# ---------------------------------------------------------------------------
# Tools Module
# ---------------------------------------------------------------------------

class ToolsModule:
    """Direct access to individual computational tool wrappers."""

    def __init__(self, sdk: ProteinDesignSDK):
        self.sdk = sdk

    @property
    def rfdiffusion(self) -> RFdiffusionWrapper:
        return RFdiffusionWrapper()

    @property
    def proteinmpnn(self) -> ProteinMPNNWrapper:
        return ProteinMPNNWrapper()

    @property
    def alphafold(self) -> AlphaFoldWrapper:
        return AlphaFoldWrapper()

    def check_all(self) -> dict[str, bool]:
        """Check availability of all tools."""
        return {
            "rfdiffusion": BackboneAgent.check_tool_available(),
            "proteinmpnn": SequenceAgent.check_tool_available(),
            "alphafold": ValidationAgent.check_tool_available(),
        }


# ---------------------------------------------------------------------------
# Config Module
# ---------------------------------------------------------------------------

class ConfigModule:
    """Configuration management API."""

    def __init__(self, sdk: ProteinDesignSDK):
        self.sdk = sdk

    def show(self, template: Optional[str] = None) -> dict[str, Any]:
        """Show config as a dict. If template is given, show that template."""
        if template:
            return DesignConfig.from_template(template).to_dict()
        return self.sdk.config.to_dict()

    def templates(self) -> list[str]:
        """List available design templates."""
        return list_templates()

    def save(self, path: str) -> None:
        """Save current config to a YAML file."""
        self.sdk.config.save(Path(path))
