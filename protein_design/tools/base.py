from __future__ import annotations
"""Base class for external tool wrappers.

Each tool wrapper provides:
- check_available() — verify the tool is installed
- run() — execute via subprocess
- run_dry() — generate synthetic output for testing without GPU
"""


import subprocess
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Optional

from ..core.exceptions import ToolExecutionError, ToolNotFoundError


class ToolWrapper(ABC):
    """Abstract base for external computational tool wrappers.

    Subclasses wrap RFdiffusion, ProteinMPNN, AlphaFold, etc.
    Each wrapper handles:
    - Environment activation (conda env)
    - Subprocess invocation
    - Output parsing
    - Dry-run mock generation
    """

    tool_name: str = "unknown"
    install_url: str = ""

    @classmethod
    @abstractmethod
    def check_available(cls, install_dir: str = "") -> bool:
        """Check if the tool is installed and accessible.

        Returns True if the tool's executable/scripts can be found.
        """
        ...

    @classmethod
    @abstractmethod
    def get_version(cls, install_dir: str = "") -> str:
        """Get the installed tool version string."""
        ...

    @abstractmethod
    def run(self, *args: Any, **kwargs: Any) -> Any:
        """Execute the tool with real computation.

        Raises ToolExecutionError on failure.
        """
        ...

    @abstractmethod
    def run_dry(self, *args: Any, **kwargs: Any) -> Any:
        """Mock execution: generate synthetic output for pipeline testing.

        Should produce output with the same structure as run()
        but with randomized reasonable values.
        """
        ...

    # ------------------------------------------------------------------
    # Shared subprocess utilities
    # ------------------------------------------------------------------

    def _run_command(
        self,
        cmd: list[str],
        cwd: str | None = None,
        conda_env: str = "",
        timeout_seconds: int = 3600,
        capture_output: bool = True,
    ) -> subprocess.CompletedProcess:
        """Run a command via subprocess, optionally within a conda environment.

        If conda_env is provided, wraps the command with:
            conda run -n <env> <cmd>
        """
        if conda_env:
            prefix = ["conda", "run", "-n", conda_env]
            if not capture_output:
                prefix.append("--no-capture-output")
            cmd = prefix + cmd

        try:
            result = subprocess.run(
                cmd,
                cwd=cwd,
                capture_output=capture_output,
                text=True,
                timeout=timeout_seconds,
            )
            if result.returncode != 0:
                stderr = result.stderr[:500] if result.stderr else ""
                raise ToolExecutionError(
                    f"{self.tool_name} exited with code {result.returncode}:\n{stderr}"
                )
            return result
        except subprocess.TimeoutExpired as exc:
            raise ToolExecutionError(
                f"{self.tool_name} timed out after {timeout_seconds}s"
            ) from exc
        except FileNotFoundError as exc:
            raise ToolNotFoundError(
                f"{self.tool_name} command not found. Install: {self.install_url}"
            ) from exc

    def _ensure_output_dir(self, path: Path) -> Path:
        """Create output directory if it doesn't exist."""
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        return path


def find_executable(name: str, install_dir: str = "") -> Optional[str]:
    """Find a command or script, returning its path or None."""
    import shutil
    if install_dir:
        script_path = Path(install_dir) / name
        return str(script_path) if script_path.exists() else None
    return shutil.which(name)


def get_tools_status() -> dict:
    """Check GPU, conda, and external tool availability.

    Returns a dict with gpu, conda, tools, and platform keys.
    Used by both CLI (protein-design tools check) and server (GET /api/tools).
    """
    import platform
    import shutil
    import subprocess

    gpu_info: dict = {"available": False, "type": "none", "count": 0}
    try:
        nvidia_smi = shutil.which("nvidia-smi")
        if nvidia_smi:
            result = subprocess.run(
                [nvidia_smi, "--query-gpu=name,count", "--format=csv,noheader"],
                capture_output=True, text=True, timeout=10,
            )
            if result.returncode == 0 and result.stdout.strip():
                parts = result.stdout.strip().split(",")
                gpu_info = {
                    "available": True,
                    "type": parts[0].strip(),
                    "count": int(parts[1].strip()) if len(parts) > 1 else 1,
                }
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass

    conda_info: dict = {"available": False, "envs": []}
    try:
        conda_exe = shutil.which("conda")
        if conda_exe:
            result = subprocess.run(
                ["conda", "env", "list"],
                capture_output=True, text=True, timeout=10,
            )
            if result.returncode == 0:
                envs = [
                    line.strip().split()[0]
                    for line in result.stdout.splitlines()
                    if line.strip() and not line.startswith("#")
                ]
                conda_info = {"available": True, "envs": envs}
    except (OSError, subprocess.TimeoutExpired):
        pass

    tools = {}
    for tool_name, paths in [
        ("rfdiffusion", ["scripts/run_inference.py", "rf_diffusion/inference.py"]),
        ("proteinmpnn", ["protein_mpnn_run.py", "examples/submit_example.sh"]),
        ("alphafold", ["run_alphafold.py", "alphafold/run_alphafold.py"]),
    ]:
        found = find_executable(tool_name)
        tools[tool_name] = {
            "available": found is not None,
            "path": found,
            "install_url": {
                "rfdiffusion": "https://github.com/RosettaCommons/RFdiffusion",
                "proteinmpnn": "https://github.com/dauparas/ProteinMPNN",
                "alphafold": "https://github.com/google-deepmind/alphafold3",
            }.get(tool_name, ""),
        }

    return {
        "gpu": gpu_info,
        "conda": conda_info,
        "tools": tools,
        "platform": {
            "system": platform.system(),
            "python": platform.python_version(),
        },
    }
