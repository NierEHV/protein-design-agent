"""FastAPI server for Protein Design Agent — REST API + Web UI.

Usage:
    protein-design serve --port 8080
    # Then open http://localhost:8080
"""

from __future__ import annotations

import traceback
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

STATIC_DIR = Path(__file__).parent / "static"
OUTPUT_DIR = Path(__file__).parent.parent / "design_output"


def create_app() -> FastAPI:
    app = FastAPI(title="Protein Design Agent", version="0.1.0")

    @app.get("/", response_class=HTMLResponse)
    async def index():
        html_path = STATIC_DIR / "index.html"
        if html_path.exists():
            return html_path.read_text(encoding="utf-8")
        return "<h1>Static files not found</h1>"

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "agent": "Protein Design Agent"}

    @app.get("/api/tools")
    async def tools_status():
        from protein_design.tools.base import get_tools_status
        return get_tools_status()

    @app.get("/api/templates")
    async def templates():
        from protein_design.config import list_templates
        return {"templates": list_templates()}

    @app.post("/api/run")
    async def run_pipeline(req: dict):
        from protein_design.agents.orchestrator import PipelineOrchestrator
        from protein_design.core.config import DesignConfig
        from protein_design.core.types import DesignTask
        from protein_design.core.constants import DesignType

        design_type = req.get("design_type", "monomer")
        num_designs = req.get("num_designs", 50)
        length_lo = req.get("length_lo", 50)
        length_hi = req.get("length_hi", 200)
        template = req.get("template", design_type)

        task = DesignTask(
            design_type=DesignType(design_type),
            num_designs=num_designs,
            length_range=(length_lo, length_hi),
            description=req.get("description", f"{design_type} design"),
        )
        config = DesignConfig.from_template(template)
        config.rfdiffusion.num_designs = num_designs
        config.apply_screening_weights(design_type)

        events_log: list[dict] = []

        def on_event(event):
            events_log.append({
                "type": event.event_type,
                "message": event.message,
                "stage": event.stage_name,
                "payload": event.payload,
            })

        orch = PipelineOrchestrator()
        try:
            result = orch.run(
                task, config, OUTPUT_DIR,
                dry_run=True, use_gpu=False,
                on_event=on_event,
            )
            data = _result_to_dict(result)
            data["events"] = events_log
            data["status"] = "completed"
            return data
        except Exception as exc:
            return JSONResponse(
                {"error": str(exc), "traceback": traceback.format_exc()},
                status_code=500,
            )

    @app.get("/api/pdb/{design_id}")
    async def get_pdb(design_id: str):
        """Serve PDB file content for 3D viewer."""
        safe_id = Path(design_id).name  # strip any directory traversal
        pdb_path = (OUTPUT_DIR / "backbones" / f"{safe_id}.pdb").resolve()
        if not pdb_path.is_relative_to(OUTPUT_DIR.resolve()):
            return JSONResponse({"error": "Invalid design_id"}, status_code=400)
        if not pdb_path.exists():
            return JSONResponse({"error": f"PDB file not found: {safe_id}"}, status_code=404)
        return PlainTextResponse(pdb_path.read_text(encoding="utf-8"))

    @app.post("/api/analyze")
    async def analyze_pdb(req: dict):
        from protein_design.tools.analysis import StructureAnalyzer
        from protein_design.utils.pdb_utils import extract_chains, count_residues, extract_sequence, extract_ca_coords

        design_id = req.get("design_id", "")
        pdb_path = req.get("pdb_path", "")

        if design_id:
            pdb = OUTPUT_DIR / "backbones" / f"{design_id}.pdb"
        elif pdb_path:
            pdb = Path(pdb_path)
        else:
            return JSONResponse({"error": "design_id or pdb_path required"}, status_code=400)

        if not pdb.exists():
            return JSONResponse({"error": f"PDB not found: {pdb}"}, status_code=404)

        analyzer = StructureAnalyzer()

        chains = extract_chains(pdb)
        n_res = count_residues(pdb)
        plddt, plddt_per = analyzer.extract_plddt(pdb)

        chain_data = {}
        for ch in chains:
            seq = extract_sequence(pdb, ch)
            coords = extract_ca_coords(pdb, ch)
            chain_data[ch] = {
                "sequence": seq,
                "length": len(seq),
                "ca_coords": [[round(c[0], 3), round(c[1], 3), round(c[2], 3)] for c in coords],
            }

        return {
            "pdb": str(pdb),
            "chains": chains,
            "n_residues": n_res,
            "mean_plddt": round(plddt, 1),
            "plddt_per_residue": [round(v, 1) for v in plddt_per],
            "chains_data": chain_data,
        }

    @app.post("/api/config")
    async def get_config(req: dict):
        from protein_design.core.config import DesignConfig
        template = req.get("template", "monomer")
        config = DesignConfig.from_template(template)
        return config.to_dict()

    # Mount output dir for direct PDB file access
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    app.mount("/design_output", StaticFiles(directory=str(OUTPUT_DIR)), name="design_output")

    return app


def _result_to_dict(result) -> dict:
    return {
        "passed": len(result.passed_designs),
        "total_validated": result.total_validated,
        "total_backbones": result.total_backbones,
        "total_sequences": result.total_sequences,
        "iterations": result.iterations,
        "elapsed": round(result.elapsed_seconds, 3),
        "designs": [
            {
                "rank": s.rank,
                "design_id": s.sequence_design.backbone.design_id,
                "score": round(s.total_score, 3),
                "plddt": round(s.validation.plddt, 1),
                "rmsd": round(s.validation.rmsd, 2),
                "i_ptm": round(s.validation.i_ptm, 3),
                "pae": round(s.validation.pae, 2),
                "sequence_preview": s.sequence_design.sequence[:40],
                "mpnn_score": round(s.sequence_design.mpnn_score, 3),
                "biophysical": {
                    "solubility": round(s.biophysical.solubility, 3),
                    "aggregation": round(s.biophysical.aggregation, 3),
                    "stability": round(s.biophysical.stability, 3),
                    "immunogenicity": round(s.biophysical.immunogenicity, 3),
                } if s.biophysical else None,
            }
            for s in result.passed_designs[:20]
        ],
        "rejected": len(result.all_designs) - len(result.passed_designs),
        "report": result.report,
    }



app = create_app()


def main():
    import uvicorn
    print("\n  Starting Protein Design Agent Web UI...")
    print(f"  Open http://localhost:8080 in your browser\n")
    uvicorn.run("protein_design.server:app", host="127.0.0.1", port=8080, reload=False)


if __name__ == "__main__":
    main()
