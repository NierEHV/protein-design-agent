from __future__ import annotations
"""Configuration system for the protein design agent workflow.

Three-layer resolution:
  1. Dataclass defaults
  2. YAML file (merged recursively)
  3. Environment variable overrides (PROTEIN_DESIGN_* prefix)

All config values are typed dataclasses for IDE support and validation.
"""


import os
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any, Optional

import yaml

from .constants import (
    DEFAULT_MAX_ITERATIONS,
    DEFAULT_MAX_PAE,
    DEFAULT_MAX_RMSD,
    DEFAULT_MIN_DESIGNS_TO_PASS,
    DEFAULT_MIN_I_PTM,
    DEFAULT_MIN_PLDDT,
    DEFAULT_SCORE_WEIGHTS,
    DEFAULT_TOP_N,
    DesignType,
    ScoringMetric,
)


# ---------------------------------------------------------------------------
# Sub-config dataclasses
# ---------------------------------------------------------------------------

@dataclass
class RFdiffusionConfig:
    """RFdiffusion backbone generation settings."""
    contig: str = ""
    num_designs: int = 100
    timesteps: int = 50
    aux_potential: bool = True
    binder_mode: bool = False
    hotspot_residues: list[str] = field(default_factory=list)
    symmetry: Optional[str] = None
    scaffold_pdb: Optional[str] = None
    gpu_device: int = 0
    gpu_memory_fraction: float = 0.85
    rfdiffusion_dir: str = ""
    conda_env: str = ""


@dataclass
class ProteinMPNNConfig:
    """ProteinMPNN / LigandMPNN sequence design settings."""
    num_sequences_per_backbone: int = 4
    sampling_temperature: float = 0.1
    backbone_noise: float = 0.02
    model_name: str = "v_48_020"
    use_ligand_mpnn: bool = False
    ligand_smiles: Optional[str] = None
    fixed_residues: list[str] = field(default_factory=list)
    tied_residues: list[str] = field(default_factory=list)
    gpu_device: int = 0
    proteinmpnn_dir: str = ""
    conda_env: str = ""


@dataclass
class AlphaFoldConfig:
    """AlphaFold structure validation settings."""
    model_preset: str = "monomer_ptm"
    num_recycle: int = 3
    num_ensemble: int = 1
    max_template_date: str = "2024-01-01"
    use_gpu_relax: bool = True
    amber_relax: bool = False
    alphafold_dir: str = ""
    data_dir: str = ""
    gpu_device: int = 0
    conda_env: str = ""


@dataclass
class BiophysicalConfig:
    """Biophysical property prediction settings."""
    enable_solubility: bool = True
    enable_aggregation: bool = True
    enable_stability: bool = True
    enable_immunogenicity: bool = True
    solubility_weight: float = 0.05
    aggregation_weight: float = 0.05
    stability_weight: float = 0.05
    immunogenicity_weight: float = 0.05


@dataclass
class ScreeningConfig:
    """Screening and ranking configuration."""
    min_plddt: float = DEFAULT_MIN_PLDDT
    max_rmsd: float = DEFAULT_MAX_RMSD
    min_i_ptm: float = DEFAULT_MIN_I_PTM
    max_pae: float = DEFAULT_MAX_PAE
    min_designs_to_pass: int = DEFAULT_MIN_DESIGNS_TO_PASS
    score_weights: dict[str, float] = field(default_factory=dict)
    top_n: int = DEFAULT_TOP_N
    biophysical: BiophysicalConfig = field(default_factory=BiophysicalConfig)

    def __post_init__(self):
        if not self.score_weights:
            self.score_weights = {}


@dataclass
class LoggingConfig:
    """Logging settings."""
    level: str = "INFO"
    file: str = ""
    rich_tracebacks: bool = True


# ---------------------------------------------------------------------------
# Root config
# ---------------------------------------------------------------------------

@dataclass
class DesignConfig:
    """Root configuration aggregating all sub-configs.

    Usage:
        # From defaults
        config = DesignConfig()

        # From YAML
        config = DesignConfig.load(Path("design_config.yaml"))

        # From a named template
        config = DesignConfig.from_template("binder")
    """
    rfdiffusion: RFdiffusionConfig = field(default_factory=RFdiffusionConfig)
    proteinmpnn: ProteinMPNNConfig = field(default_factory=ProteinMPNNConfig)
    alphafold: AlphaFoldConfig = field(default_factory=AlphaFoldConfig)
    screening: ScreeningConfig = field(default_factory=ScreeningConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)

    design_type: DesignType = DesignType.MONOMER
    output_dir: str = "./design_output"
    max_iterations: int = DEFAULT_MAX_ITERATIONS

    # Non-serialized runtime fields
    _config_path: Optional[Path] = field(default=None, repr=False)

    # ------------------------------------------------------------------
    # Factory methods
    # ------------------------------------------------------------------

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "DesignConfig":
        """Load config from YAML, merge with defaults, apply env overrides."""
        config = cls()

        if path is not None:
            path = Path(path)
        if path is not None and path.exists():
            with open(path, "r", encoding="utf-8") as fh:
                data = yaml.safe_load(fh) or {}
            config = cls.from_dict(data)
            config._config_path = path

        config = cls._apply_env_overrides(config)
        return config

    @classmethod
    def from_template(cls, template_name: str) -> "DesignConfig":
        """Load a named template (binder, enzyme, monomer)."""
        template_dir = Path(__file__).parent.parent / "config" / "templates"
        template_path = template_dir / f"{template_name}.yaml"
        if not template_path.exists():
            available = [
                p.stem for p in template_dir.glob("*.yaml")
            ]
            raise FileNotFoundError(
                f"Template '{template_name}' not found. Available: {available}"
            )
        config = cls.load(template_path)
        config._config_path = template_path
        return config

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DesignConfig":
        """Build a DesignConfig from a raw dict (typically from YAML)."""
        config = cls()
        for key, value in data.items():
            if hasattr(config, key):
                attr = getattr(config, key)
                if is_dataclass(attr) and isinstance(value, dict):
                    # Recursively merge into sub-dataclass
                    merged = _merge_into_dataclass(attr, value)
                    setattr(config, key, merged)
                else:
                    setattr(config, key, value)
        return config

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain dict (excluding private fields)."""
        result: dict[str, Any] = {}
        for f in fields(self):
            if f.name.startswith("_"):
                continue
            value = getattr(self, f.name)
            if is_dataclass(value):
                result[f.name] = _dataclass_to_dict(value)
            else:
                result[f.name] = value
        return result

    def save(self, path: Optional[Path] = None) -> None:
        """Write current config to a YAML file."""
        target = path or self._config_path
        if target is None:
            raise ValueError("No path specified for config save.")
        data = self.to_dict()
        with open(target, "w", encoding="utf-8") as fh:
            yaml.safe_dump(data, fh, default_flow_style=False, sort_keys=False)

    def apply_screening_weights(self, design_type: str) -> None:
        """Apply default score weights for a given design type, if none set."""
        if self.screening.score_weights:
            return
        defaults = DEFAULT_SCORE_WEIGHTS.get(design_type, {})
        self.screening.score_weights = dict(defaults)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _apply_env_overrides(config: "DesignConfig") -> "DesignConfig":
        """Apply environment variable overrides (PROTEIN_DESIGN_* prefix)."""
        env_map = {
            "PROTEIN_DESIGN_OUTPUT_DIR": "output_dir",
            "PROTEIN_DESIGN_GPU_DEVICE": "rfdiffusion.gpu_device",
            "PROTEIN_DESIGN_MPNN_TEMP": "proteinmpnn.sampling_temperature",
            "PROTEIN_DESIGN_MIN_PLDDT": "screening.min_plddt",
            "PROTEIN_DESIGN_MAX_RMSD": "screening.max_rmsd",
            "PROTEIN_DESIGN_MIN_I_PTM": "screening.min_i_ptm",
        }
        for env_var, dotted_path in env_map.items():
            value = os.environ.get(env_var)
            if value is not None:
                _set_dotted_attr(config, dotted_path, value)
        return config


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _merge_into_dataclass(dc_instance: Any, data: dict[str, Any]) -> Any:
    """Recursively merge a dict into a dataclass instance."""
    for key, value in data.items():
        if hasattr(dc_instance, key):
            current = getattr(dc_instance, key)
            if is_dataclass(current) and isinstance(value, dict):
                setattr(dc_instance, key, _merge_into_dataclass(current, value))
            else:
                setattr(dc_instance, key, value)
    return dc_instance


def _dataclass_to_dict(dc_instance: Any) -> dict[str, Any]:
    """Convert a dataclass instance to a plain dict."""
    result: dict[str, Any] = {}
    for f in fields(dc_instance):
        value = getattr(dc_instance, f.name)
        if is_dataclass(value):
            result[f.name] = _dataclass_to_dict(value)
        else:
            result[f.name] = value
    return result


def _set_dotted_attr(obj: Any, dotted_path: str, value: str) -> None:
    """Set an attribute via dotted path, converting the value if needed."""
    parts = dotted_path.split(".")
    for part in parts[:-1]:
        obj = getattr(obj, part)
    target_attr = parts[-1]
    current = getattr(obj, target_attr)
    # Type-coerce the string value
    if isinstance(current, bool):
        setattr(obj, target_attr, value.lower() in ("true", "1", "yes"))
    elif isinstance(current, int):
        setattr(obj, target_attr, int(value))
    elif isinstance(current, float):
        setattr(obj, target_attr, float(value))
    else:
        setattr(obj, target_attr, value)
