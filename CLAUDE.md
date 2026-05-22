# CLAUDE.md — Protein Design Agent

## Project Context

AI-driven computational protein design agent based on David Baker Lab's pipeline:
RFdiffusion → ProteinMPNN → AlphaFold → Screening.

## Available Skills — Use Proactively

When working on this project, always consider whether a skill can accelerate the task.
Invoke via Skill tool with the skill name (no leading slash).

### Code Quality & Architecture
| Skill | When to Use |
|-------|-------------|
| `tdd` | Building features or fixing bugs — write tests first, red-green-refactor loop |
| `improve-codebase-architecture` | Refactoring, finding deepening opportunities, consolidating modules, improving testability |
| `karpathy-guidelines` | Writing/reviewing/refactoring code — avoid overcomplication, surgical changes, verifiable success criteria |
| `diagnose` | Hard bugs, performance regressions, anything broken/throwing/failing. Reproduce → minimise → hypothesise → instrument → fix |

### Planning & Design
| Skill | When to Use |
|-------|-------------|
| `grill-me` | User wants to stress-test a plan or design. Interview relentlessly until decision tree resolved |
| `grill-with-docs` | Same as grill-me but against existing domain model. Updates CONTEXT.md/ADRs inline |
| `zoom-out` | User needs big-picture context or understanding how code fits into larger system |
| `prototype` | Build throwaway prototypes to flush out designs before committing. Terminal app or UI variations |
| `to-prd` | Convert conversation context into a PRD and publish to issue tracker |
| `to-issues` | Break a plan/spec/PRD into independently-grabbable vertical-slice issues |

### Documentation & Communication
| Skill | When to Use |
|-------|-------------|
| `doc-coauthoring` | Co-authoring documents, proposals, technical specs |
| `internal-comms` | Writing internal communications, status updates, announcements |
| `caveman` | Explaining complex concepts in simple terms |
| `write-a-skill` | Creating a new skill from scratch or improving an existing one |

### UI & Visual
| Skill | When to Use |
|-------|-------------|
| `frontend-design` | Creating distinctive production-grade frontend interfaces |
| `canvas-design` | Creating visual art, diagrams, posters in .png/.pdf |
| `web-artifacts-builder` | Building complex multi-component HTML artifacts with interactivity |
| `webapp-testing` | Testing web applications with Playwright |
| `algorithmic-art` | Generating algorithmic art with p5.js |
| `theme-factory` | Applying consistent theming to artifacts |
| `brand-guidelines` | Applying Anthropic brand styling to artifacts |

### File & Data
| Skill | When to Use |
|-------|-------------|
| `pdf` | PDF manipulation, extraction, form filling, merging |
| `docx` | Creating/editing .docx Word documents |
| `xlsx` | Creating/editing .xlsx Excel spreadsheets |
| `pptx` | Creating/editing .pptx PowerPoint presentations |

### Meta & Infrastructure
| Skill | When to Use |
|-------|-------------|
| `skill-creator` | Creating new skills, running evals, optimizing skill descriptions |
| `mcp-builder` | Building MCP (Model Context Protocol) servers |
| `claude-api` | Guidance on Claude API usage, tool use, SDK |

### Workflow
| Skill | When to Use |
|-------|-------------|
| `triage` | Managing issue workflow through state machine with triage roles |
| `slack-gif-creator` | Creating animated GIFs optimized for Slack |

## Key Rule

**Before writing code for any non-trivial task**, scan this list and ask: could a skill help?
- Bug fix → `diagnose`
- New feature → `tdd` + `karpathy-guidelines`
- Architecture change → `improve-codebase-architecture` + `grill-me`
- Design decision → `grill-me` or `prototype`
- Complex UI → `frontend-design`
- Planning → `to-issues` or `to-prd`

## Project-Specific Conventions

- Python 3.8+ with `from __future__ import annotations`
- Frozen dataclasses for domain types (immutable, hashable)
- Pure Python algorithms preferred over external ML deps for dry-run mode
- Web UI: Tailwind CSS dark theme, Chart.js, NGL.js 3D viewer
- Tests: custom test runner at `test_runner.py` (run with `python test_runner.py`)
- CLI: Click-based at `protein_design/cli.py` — entry point `protein-design`
- Server: FastAPI at `protein_design/server.py` — `protein-design serve --port 8080`
