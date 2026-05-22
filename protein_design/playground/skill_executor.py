from __future__ import annotations
"""Subprocess CLI entry point for skill execution.

Bridges the M-A-P subprocess skill model to the existing domain layer.
Usage: python -m protein_design.playground.skill_executor <tool_name>
Reads JSON arguments from stdin, writes JSON result to stdout.

Supported tools:
    design_binder, design_enzyme, design_monomer,
    validate_design, analyze_structure, list_templates, show_config,
    fs_read, fs_write, fs_list
"""

import json
import sys
from pathlib import Path

WORKSPACE = Path(__file__).parent.parent.parent / "design_output"


def main():
    if len(sys.argv) < 2:
        result = {"error": "Usage: skill_executor <tool_name>"}
        print(json.dumps(result))
        sys.exit(1)

    tool_name = sys.argv[1]

    # Read input from stdin
    try:
        raw = sys.stdin.read()
        args = json.loads(raw) if raw.strip() else {}
    except (json.JSONDecodeError, OSError):
        args = {}

    try:
        result = dispatch(tool_name, args)
    except Exception as exc:
        result = {"error": str(exc), "tool": tool_name}

    print(json.dumps(result, default=str, ensure_ascii=False))


def dispatch(tool_name: str, args: dict) -> dict:
    """Route to the appropriate handler."""
    if tool_name.startswith("fs_"):
        return _handle_filesystem(tool_name, args)

    # Delegate to protein design handler
    from protein_design.handlers.protein_design_handler import ProteinDesignHandler
    handler = ProteinDesignHandler()
    method_name = f"do_{tool_name}"
    if not hasattr(handler, method_name):
        return {"error": f"Unknown tool: {tool_name}"}

    method = getattr(handler, method_name)
    outcome = method(args)

    # Convert StepOutcome to plain dict
    result = {"data": outcome.data if isinstance(outcome.data, (dict, list, str, int, float, bool)) else str(outcome.data)}
    if outcome.next_prompt:
        result["next"] = outcome.next_prompt
    return result


def _handle_filesystem(tool_name: str, args: dict) -> dict:
    """Builtin filesystem operations."""
    path = Path(args.get("path", "."))
    if not path.is_absolute():
        path = WORKSPACE / path

    if tool_name == "fs_read":
        if not path.exists():
            return {"error": f"File not found: {path}"}
        offset = args.get("offset", 0)
        limit = args.get("limit")
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        if limit:
            lines = lines[offset:offset + limit]
        else:
            lines = lines[offset:]
        return {"content": "\n".join(lines), "lines": len(lines), "path": str(path)}

    elif tool_name == "fs_write":
        content = args.get("content", "")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return {"written": len(content), "path": str(path)}

    elif tool_name == "fs_list":
        recursive = args.get("recursive", False)
        if not path.exists():
            return {"error": f"Directory not found: {path}"}
        if recursive:
            entries = []
            for p in sorted(path.rglob("*")):
                entries.append({"name": str(p.relative_to(path)), "type": "dir" if p.is_dir() else "file"})
        else:
            entries = []
            for p in sorted(path.iterdir()):
                entries.append({"name": p.name, "type": "dir" if p.is_dir() else "file"})
        return {"entries": entries, "path": str(path), "count": len(entries)}

    return {"error": f"Unknown filesystem tool: {tool_name}"}


if __name__ == "__main__":
    main()
