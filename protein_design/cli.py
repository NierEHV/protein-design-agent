from __future__ import annotations
"""CLI entry point for the Protein Design Agent.

Commands:
    protein-design run <binder|enzyme|monomer>  Run full design pipeline
    protein-design validate --design-dir <path>  Validate existing designs
    protein-design analyze <pdb>                 Analyze a PDB structure
    protein-design config show                   Show configuration
    protein-design config templates              List available templates
    protein-design config init                   Generate a config file
    protein-design scaffold <type> --name <name> Scaffold a new project
    protein-design serve                         Start GA-compatible agent server
"""


import json
import sys
from pathlib import Path
from typing import Optional

import click

from .agents.orchestrator import PipelineOrchestrator
from .agents.screening_agent import ScreeningAgent
from .config import list_templates
from .core.config import DesignConfig
from .core.constants import DesignType
from .core.events import PipelineEvent
from .core.types import DesignTask, PipelineResult
from .tools.analysis import StructureAnalyzer


# ---------------------------------------------------------------------------
# CLI event callback
# ---------------------------------------------------------------------------

def _cli_event_callback(event: PipelineEvent) -> None:
    """Print pipeline events to the terminal."""
    icon_map = {
        "pipeline_started": "[START]",
        "pipeline_completed": "[DONE]",
        "stage_started": ">",
        "stage_completed": "+",
        "stage_failed": "x",
        "loopback_triggered": "->",
        "design_passed": "*",
    }
    icon = icon_map.get(event.event_type.value, ".")
    click.echo(f"  {icon} {event.message}")


# ---------------------------------------------------------------------------
# Root group
# ---------------------------------------------------------------------------

@click.group()
@click.option("--config", "-c", type=click.Path(exists=True), help="Path to config YAML")
@click.option("--verbose", "-v", is_flag=True, help="Verbose output")
@click.option("--gpu/--no-gpu", default=True, help="Use GPU if available")
@click.pass_context
def main(ctx, config, verbose, gpu):
    """Protein Design Agent — AI-driven computational protein design.

    Based on David Baker Lab's standardized workflow:
    RFdiffusion → ProteinMPNN → AlphaFold → Screening.

    Supports binder design, enzyme design, and unconditional monomer generation.
    """
    ctx.ensure_object(dict)
    ctx.obj["config_path"] = config
    ctx.obj["verbose"] = verbose
    ctx.obj["use_gpu"] = gpu


# ---------------------------------------------------------------------------
# run — execute design pipeline
# ---------------------------------------------------------------------------

@main.command("run")
@click.argument("design_type", type=click.Choice(["binder", "enzyme", "monomer"]))
@click.option("--target", "-t", type=click.Path(exists=True), help="Target PDB file")
@click.option("--chain", default="A", help="Target chain ID")
@click.option("--hotspots", help="Hotspot residues, comma-separated (e.g., 'A:12,A:45,A:103')")
@click.option("--num-designs", "-n", type=int, help="Number of designs to generate")
@click.option("--length", "-l", default="50-200", help="Length range (e.g., '50-70')")
@click.option("--output-dir", "-o", type=click.Path(), default="./design_output")
@click.option("--dry-run", is_flag=True, help="Mock mode — no real computation")
@click.option("--request", "-r", help="Natural language design request (LLM-powered task analysis)")
@click.pass_context
def run_design(
    ctx,
    design_type: str,
    target: Optional[str],
    chain: str,
    hotspots: Optional[str],
    num_designs: Optional[int],
    length: str,
    output_dir: str,
    dry_run: bool,
    request: Optional[str],
):
    """Run the full protein design pipeline.

    DESIGN_TYPE: binder, enzyme, or monomer.

    Examples:\n
      protein-design run binder --target spike.pdb --hotspots "A:12,A:45"\n
      protein-design run monomer --num-designs 50 --length 80-120\n
      protein-design run enzyme --target motif.pdb --ligand "CCO"
    """
    # Parse length range
    lo, hi = 50, 200
    if "-" in length:
        parts = length.split("-")
        lo, hi = int(parts[0]), int(parts[1])

    # Parse hotspots
    hotspot_list = None
    if hotspots:
        hotspot_list = [h.strip() for h in hotspots.split(",")]

    # Build task
    if request:
        orch = PipelineOrchestrator()
        task = orch.analyze_task(request)
    else:
        task = DesignTask(
            design_type=DesignType(design_type),
            target_pdb=Path(target) if target else None,
            target_chain=chain,
            hotspot_residues=hotspot_list,
            num_designs=num_designs or _default_num_designs(design_type),
            length_range=(lo, hi),
            description=f"{design_type} design: {target or 'de novo'}",
        )

    # Load config
    config_path = ctx.obj.get("config_path")
    if config_path:
        config = DesignConfig.load(Path(config_path))
    else:
        config = DesignConfig.from_template(design_type)

    if num_designs:
        config.rfdiffusion.num_designs = num_designs
    config.output_dir = output_dir

    # Run pipeline
    click.echo(f"\n{'='*60}")
    click.echo(f"  Protein Design Pipeline: {design_type.upper()}")
    click.echo(f"  Target: {target or 'N/A (de novo)'}")
    click.echo(f"  Designs: {config.rfdiffusion.num_designs}")
    click.echo(f"  Mode: {'DRY RUN (mock)' if dry_run else 'REAL (GPU)'}")
    click.echo(f"{'='*60}\n")

    orch = PipelineOrchestrator()
    result = orch.run(
        task, config, Path(output_dir),
        dry_run=dry_run,
        use_gpu=ctx.obj["use_gpu"],
        on_event=_cli_event_callback if ctx.obj["verbose"] else None,
    )

    _print_result(result)


# ---------------------------------------------------------------------------
# validate
# ---------------------------------------------------------------------------

@main.command("validate")
@click.option("--design-dir", "-d", type=click.Path(exists=True), required=True)
@click.option("--min-plddt", type=float, default=80.0)
@click.option("--max-rmsd", type=float, default=2.0)
@click.option("--output", "-o", type=click.Path(), help="CSV output path")
def validate_designs(design_dir: str, min_plddt: float, max_rmsd: float, output: Optional[str]):
    """Validate existing designs and compute quality metrics."""
    from .core.config import ScreeningConfig
    from .agents.screening_agent import ScreeningAgent

    design_path = Path(design_dir)
    click.echo(f"Validating designs in {design_path}...")

    analyzer = StructureAnalyzer()
    pdb_files = sorted(design_path.glob("**/*.pdb"))
    click.echo(f"Found {len(pdb_files)} PDB files\n")

    rows: list[dict] = []
    for pdb in pdb_files:
        plddt, _ = analyzer.extract_plddt(pdb)
        status = "PASS" if plddt >= min_plddt else "FAIL"
        rows.append({"pdb": pdb.name, "plddt": plddt, "status": status})

    # Display
    click.echo(f"{'PDB':<30} {'pLDDT':>8} {'Status':>8}")
    click.echo("-" * 48)
    for row in sorted(rows, key=lambda r: r["plddt"], reverse=True):
        click.echo(f"{row['pdb']:<30} {row['plddt']:>8.1f} {row['status']:>8}")

    passed = sum(1 for r in rows if r["status"] == "PASS")
    click.echo(f"\n{passed}/{len(rows)} designs pass (pLDDT > {min_plddt})")

    if output:
        import csv
        with open(output, "w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=["pdb", "plddt", "status"])
            writer.writeheader()
            writer.writerows(rows)
        click.echo(f"Results written to {output}")


# ---------------------------------------------------------------------------
# analyze
# ---------------------------------------------------------------------------

@main.command("analyze")
@click.argument("pdb_path", type=click.Path(exists=True))
@click.option("--reference", "-r", type=click.Path(exists=True), help="Reference PDB for RMSD")
@click.option("--output", "-o", type=click.Path(), help="Output JSON path")
def analyze_pdb(pdb_path: str, reference: Optional[str], output: Optional[str]):
    """Analyze a single PDB structure.

    Extracts pLDDT, computes RMSD to reference if provided, and reports
    per-residue confidence metrics.
    """
    from .utils.pdb_utils import count_residues, extract_chains, extract_sequence

    pdb = Path(pdb_path)
    click.echo(f"\nAnalyzing: {pdb.name}\n")

    analyzer = StructureAnalyzer()
    chains = extract_chains(pdb)
    n_res = count_residues(pdb)
    plddt, plddt_per = analyzer.extract_plddt(pdb)

    click.echo(f"  Chains:      {', '.join(chains)}")
    click.echo(f"  Residues:    {n_res}")
    click.echo(f"  Mean pLDDT:  {plddt:.1f}")
    click.echo(f"  pLDDT > 90:  {sum(1 for v in plddt_per if v >= 90)} residues")
    click.echo(f"  pLDDT < 50:  {sum(1 for v in plddt_per if v < 50)} residues")

    if reference:
        ref = Path(reference)
        rmsd = analyzer.compute_rmsd(pdb, ref)
        tm = analyzer.compute_tm_score(pdb, ref)
        click.echo(f"  RMSD:        {rmsd:.2f} Å")
        click.echo(f"  TM-score:    {tm:.3f}")

    for chain in chains:
        seq = extract_sequence(pdb, chain)
        click.echo(f"\n  Chain {chain} ({len(seq)} aa):")
        click.echo(f"    {seq[:60]}{'...' if len(seq) > 60 else ''}")

    if output:
        result = {
            "pdb": str(pdb),
            "chains": chains,
            "n_residues": n_res,
            "mean_plddt": plddt,
        }
        if reference:
            result["rmsd"] = rmsd
            result["tm_score"] = tm
        with open(output, "w") as fh:
            json.dump(result, fh, indent=2)
        click.echo(f"\nResults written to {output}")


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

@main.group(name="config")
def config_cmd():
    """Configuration management commands."""


@config_cmd.command("show")
@click.option("--template", "-t", help="Template name to display")
def config_show(template: Optional[str]):
    """Show current or template configuration."""
    if template:
        config = DesignConfig.from_template(template)
    else:
        config = DesignConfig()

    click.echo(json.dumps(config.to_dict(), indent=2, default=str))


@config_cmd.command("templates")
def config_templates():
    """List available design templates."""
    templates = list_templates()
    click.echo("Available templates:")
    for t in templates:
        cfg = DesignConfig.from_template(t)
        click.echo(
            f"  {t:<12} — "
            f"type={cfg.design_type}, "
            f"designs={cfg.rfdiffusion.num_designs}, "
            f"seqs/bb={cfg.proteinmpnn.num_sequences_per_backbone}"
        )


@config_cmd.command("init")
@click.option("--template", "-t", required=True, type=click.Choice(["binder", "enzyme", "monomer"]))
@click.option("--output", "-o", default="design_config.yaml", type=click.Path())
def config_init(template: str, output: str):
    """Generate a config file from a template."""
    config = DesignConfig.from_template(template)
    config.save(Path(output))
    click.echo(f"Configuration written to {output}")


# ---------------------------------------------------------------------------
# scaffold
# ---------------------------------------------------------------------------

@main.group(name="tools")
def tools_cmd():
    """Tool status and dependency checking."""


@tools_cmd.command("check")
@click.option("--json-output", is_flag=True, help="Machine-readable JSON output")
def tools_check(json_output: bool):
    """Check availability of external tools and dependencies.

    Reports GPU status, conda environments, and tool availability
    (RFdiffusion, ProteinMPNN, AlphaFold).

    Examples:
      protein-design tools check
      protein-design tools check --json-output
    """
    from .tools.base import get_tools_status

    if json_output:
        result = get_tools_status()
        click.echo(json.dumps(result, indent=2))
    else:
        _print_tools_pretty()


def _print_tools_pretty() -> None:
    from .tools.base import get_tools_status
    data = get_tools_status()

    click.echo(f"\n  {'='*50}")
    click.echo(f"  Protein Design Agent — Tool Status")
    click.echo(f"  {'='*50}\n")

    # Platform
    p = data["platform"]
    click.echo(f"  Platform:  {p['system']} / Python {p['python']}")

    # GPU
    gpu = data["gpu"]
    if gpu["available"]:
        gpu_status = click.style("AVAILABLE", fg="green", bold=True)
        click.echo(f"  GPU:       {gpu['type']} (x{gpu['count']})  [{gpu_status}]")
    else:
        gpu_status = click.style("NOT DETECTED", fg="yellow")
        click.echo(f"  GPU:       {gpu_status} (CPU-only mode)")

    # Conda
    conda = data["conda"]
    if conda["available"]:
        click.echo(f"  Conda:     Available ({len(conda['envs'])} environments)")
    else:
        conda_status = click.style("NOT FOUND", fg="yellow")
        click.echo(f"  Conda:     {conda_status}")

    # Tools
    click.echo(f"\n  {'Tool':<16} {'Status':<14} {'Path'}")
    click.echo(f"  {'-'*16} {'-'*14} {'-'*30}")
    for tool_name, info in data["tools"].items():
        if info["available"]:
            status = click.style("[OK] Available", fg="green")
        else:
            status = click.style("[--] Not found", fg="yellow")
        path = info["path"] or info["install_url"]
        click.echo(f"  {tool_name:<16} {status:<14} {path}")

    click.echo("")


@main.command("scaffold")
@click.argument("design_type", type=click.Choice(["binder", "enzyme", "monomer"]))
@click.option("--name", "-n", required=True, help="Project name")
@click.option("--base-dir", "-b", type=click.Path(), default="./projects")
def scaffold_project(design_type: str, name: str, base_dir: str):
    """Scaffold a new protein design project directory."""
    project_dir = Path(base_dir) / name
    dirs = [
        "backbones",
        "sequences",
        "validation",
        "screening",
        "reports",
        "notebooks",
    ]
    for d in dirs:
        (project_dir / d).mkdir(parents=True, exist_ok=True)

    # Copy template config
    config = DesignConfig.from_template(design_type)
    config.output_dir = str(project_dir)
    config.save(project_dir / "config.yaml")

    # Write README
    (project_dir / "README.md").write_text(
        f"# {name}\n\n"
        f"Design type: {design_type}\n"
        f"Created: {__import__('datetime').datetime.now().isoformat()}\n\n"
        f"## Directory Structure\n"
        f"- `backbones/` — RFdiffusion backbone PDBs\n"
        f"- `sequences/` — ProteinMPNN sequence FASTA files\n"
        f"- `validation/` — AlphaFold predictions and metrics\n"
        f"- `screening/` — Filtered and ranked designs\n"
        f"- `reports/` — Design reports\n"
        f"- `notebooks/` — Jupyter analysis notebooks\n"
    )

    click.echo(f"Project scaffolded at: {project_dir}")
    click.echo(f"  cd {project_dir}")
    click.echo(f"  protein-design run {design_type} --config config.yaml")


# ---------------------------------------------------------------------------
# serve — start GA-compatible agent
# ---------------------------------------------------------------------------

@main.command("serve")
@click.option("--port", "-p", type=int, default=8080, help="HTTP server port")
@click.option("--host", default="127.0.0.1", help="Bind address")
@click.option("--reload/--no-reload", default=False, help="Auto-reload on code changes")
def serve_agent(port: int, host: str, reload: bool):
    """Start the Protein Design Agent web UI.

    Opens an interactive web interface with real-time pipeline visualization,
    3D protein structure viewer, and quality metric charts.

    Visit http://localhost:8080 after starting.
    """
    try:
        import uvicorn
        from .server import app
    except ImportError as e:
        click.echo(f"Missing dependencies: {e}")
        click.echo("Install with: pip install fastapi uvicorn")
        sys.exit(1)

    click.echo(f"\n  Protein Design Agent Web UI")
    click.echo(f"  {'='*40}")
    click.echo(f"  Open: http://{host}:{port}")
    click.echo(f"  Press Ctrl+C to stop.\n")

    uvicorn.run(
        "protein_design.server:app",
        host=host,
        port=port,
        reload=reload,
        log_level="info",
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _default_num_designs(design_type: str) -> int:
    return {"binder": 200, "enzyme": 300, "monomer": 100}.get(design_type, 100)


def _print_result(result: PipelineResult) -> None:
    """Pretty-print pipeline results."""
    click.echo(f"\n{'='*60}")
    click.echo(f"  Pipeline Complete")
    click.echo(f"  {'='*60}")
    click.echo(f"  Designs passed:  {len(result.passed_designs)}/{result.total_validated}")
    click.echo(f"  Backbones:       {result.total_backbones}")
    click.echo(f"  Sequences:       {result.total_sequences}")
    click.echo(f"  Iterations:      {result.iterations}")
    click.echo(f"  Time:            {result.elapsed_seconds:.1f}s")

    if result.passed_designs:
        click.echo(f"\n  Top Designs:")
        click.echo(f"  {'Rank':<6} {'ID':<16} {'Score':<8} {'pLDDT':<8} {'RMSD':<8} {'i_pTM':<8}")
        click.echo(f"  {'-'*54}")
        for s in result.passed_designs[:5]:
            click.echo(
                f"  {s.rank:<6} "
                f"{s.sequence_design.backbone.design_id:<16} "
                f"{s.total_score:<8.3f} "
                f"{s.validation.plddt:<8.1f} "
                f"{s.validation.rmsd:<8.2f} "
                f"{s.validation.i_ptm:<8.3f}"
            )

    click.echo("")


if __name__ == "__main__":
    main()
