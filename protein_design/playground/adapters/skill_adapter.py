from __future__ import annotations
"""Skill adapter: wraps PROTEIN_DESIGN_TOOLS as M-A-P skill definitions.

Reads the 7 OpenAI function-calling tool definitions from the existing
protein_design_handler and converts them to the M-A-P skill format
(name, description, instruction, tool dict with command/input_schema/input_mode).

Also adds filesystem builtin tools (fs_read, fs_write, fs_list).
"""

from pathlib import Path

# Import the canonical tool definitions from the existing handler
from protein_design.handlers.protein_design_handler import PROTEIN_DESIGN_TOOLS

SKILL_EXECUTOR = "python -m protein_design.playground.skill_executor"


def build_skill_registry() -> dict[str, dict]:
    """Build a registry of all available skills (protein design + filesystem).

    Returns a dict mapping skill_id -> skill_def with tool schemas.
    """
    registry: dict[str, dict] = {}

    # --- Protein design skills (from handler tool definitions) ---
    _TOOL_TO_SKILL = {
        "design_binder": {
            "id": "pd_skill_binder",
            "name": "Binder Design Pipeline",
            "description": "Full RFdiffusion→ProteinMPNN→AlphaFold binder design pipeline. Design a protein that binds to a specific target.",
            "instruction": "Use this tool to design de novo protein binders. Requires a target PDB and hotspot residues.",
        },
        "design_enzyme": {
            "id": "pd_skill_enzyme",
            "name": "Enzyme Design Pipeline",
            "description": "Full enzyme design pipeline with optional LigandMPNN. Design catalytic proteins.",
            "instruction": "Use this tool to design enzymes. Requires a target/motif PDB. Optional ligand SMILES for LigandMPNN.",
        },
        "design_monomer": {
            "id": "pd_skill_monomer",
            "name": "Monomer Design Pipeline",
            "description": "Full monomer design pipeline. Generate novel de novo protein folds.",
            "instruction": "Use this tool for unconditional monomer design. Specify length range and number of designs.",
        },
        "validate_design": {
            "id": "pd_skill_validate",
            "name": "Design Validator",
            "description": "Validate a design via AlphaFold and compute quality metrics (pLDDT, RMSD, i_pTM, PAE).",
            "instruction": "Use this tool to re-validate an existing design. Provide the PDB path.",
        },
        "analyze_structure": {
            "id": "pd_skill_analyze",
            "name": "Structure Analyzer",
            "description": "Analyze a PDB structure: extract pLDDT, compute metrics, assess quality.",
            "instruction": "Use this tool to analyze any PDB file and extract structural metrics.",
        },
        "list_templates": {
            "id": "pd_skill_templates",
            "name": "Template Lister",
            "description": "List available design templates with their default configurations.",
            "instruction": "Use this tool to see what design templates are available.",
        },
        "show_config": {
            "id": "pd_skill_config",
            "name": "Config Viewer",
            "description": "Show the full configuration for a design template.",
            "instruction": "Use this tool to inspect the parameters of a design template.",
        },
    }

    for tool_def in PROTEIN_DESIGN_TOOLS:
        func = tool_def["function"]
        tool_name = func["name"]
        skill_meta = _TOOL_TO_SKILL.get(tool_name)
        if not skill_meta:
            continue

        registry[skill_meta["id"]] = {
            "id": skill_meta["id"],
            "name": skill_meta["name"],
            "description": skill_meta["description"],
            "instruction": skill_meta["instruction"],
            "tool": {
                "command": f"{SKILL_EXECUTOR} {tool_name}",
                "input_schema": func["parameters"],
                "input_mode": "stdin_json",
                "timeout_seconds": 7200,
                "description": func["description"],
            },
        }

    # --- Filesystem builtin skills ---
    registry["fs_read"] = {
        "id": "fs_read",
        "name": "Read File",
        "description": "Read the contents of a file in the workspace.",
        "instruction": "Use to read PDB files, FASTA files, config YAML, or output logs.",
        "tool": {
            "command": f"{SKILL_EXECUTOR} fs_read",
            "input_schema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative or absolute path to the file."},
                    "offset": {"type": "integer", "description": "Line number to start reading from."},
                    "limit": {"type": "integer", "description": "Maximum number of lines to read."},
                },
                "required": ["path"],
            },
            "input_mode": "stdin_json",
            "timeout_seconds": 30,
            "description": "Read file contents from the workspace.",
        },
    }
    registry["fs_write"] = {
        "id": "fs_write",
        "name": "Write File",
        "description": "Write content to a file in the workspace.",
        "instruction": "Use to save sequences, reports, or modified configurations.",
        "tool": {
            "command": f"{SKILL_EXECUTOR} fs_write",
            "input_schema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to write the file to."},
                    "content": {"type": "string", "description": "Content to write."},
                },
                "required": ["path", "content"],
            },
            "input_mode": "stdin_json",
            "timeout_seconds": 30,
            "description": "Write content to a file in the workspace.",
        },
    }
    registry["fs_list"] = {
        "id": "fs_list",
        "name": "List Directory",
        "description": "List files and directories in a workspace path.",
        "instruction": "Use to explore the workspace directory structure.",
        "tool": {
            "command": f"{SKILL_EXECUTOR} fs_list",
            "input_schema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Directory path to list."},
                    "recursive": {"type": "boolean", "description": "List recursively."},
                },
                "required": ["path"],
            },
            "input_mode": "stdin_json",
            "timeout_seconds": 30,
            "description": "List directory contents in the workspace.",
        },
    }

    return registry


def get_openai_tools(registry: dict[str, dict]) -> list[dict]:
    """Convert skill registry entries to OpenAI function-calling tool schemas."""
    tools: list[dict] = []
    for skill_id, skill in registry.items():
        tool = skill.get("tool")
        if not tool:
            continue
        tools.append({
            "type": "function",
            "function": {
                "name": skill_id,
                "description": tool.get("description", skill.get("description", "")),
                "parameters": tool.get("input_schema", {"type": "object", "properties": {}, "required": []}),
            },
        })
    return tools


def get_skill_instruction_block(registry: dict[str, dict]) -> str:
    """Build an XML-style skill description block for the LLM system prompt."""
    lines = ["<available_skills>"]
    for skill_id, skill in registry.items():
        name = skill.get("name", skill_id)
        desc = skill.get("description", "")
        instruction = skill.get("instruction", "")
        lines.append(f"  <skill id=\"{skill_id}\" name=\"{name}\">")
        lines.append(f"    <description>{desc}</description>")
        if instruction:
            lines.append(f"    <instruction>{instruction}</instruction>")
        lines.append("  </skill>")
    lines.append("</available_skills>")
    return "\n".join(lines)
