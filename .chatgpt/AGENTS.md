# Project guidance for Codex

Read `.chatgpt/README.md` and `.chatgpt/MEMORY.md` when starting work in this repository.
Project skills are available under `.chatgpt/skills/<name>/SKILL.md`; read the
relevant skill before applying its workflow. These paths share Claude's existing
files, rather than maintaining separate copies.

For Python generator changes, also read `02_python_automation/CLAUDE.md`.
Use the current documentation and requirements under `99_documentation/03_code/`
and the active `01_plans/PLAN.md` and `OPEN_TOPICS.md`. Archived documents are
historical evidence, not current instructions.

The shared historical memory at `.chatgpt/memory/` is consulted only when the
user requests it, as its own use rule requires. Keep short Codex session notes
in `.chatgpt/MEMORY.md`; do not silently turn observations into project rulings.

Claude-specific model names and tool references in shared skills require an
available equivalent; do not claim to run unavailable models or tools.

## Shared-skill model mapping

User-approved mapping (2026-10-26), including versioned Claude model names:

- Opus -> `gpt-6-luna`, reasoning effort `medium` (analysis, planning, review).
- Sonnet -> `gpt-6-sol`, reasoning effort `medium` (implementation, tests, fixes).

Apply this mapping when a shared skill assigns work to these models. When
delegating, select the mapped model and effort explicitly. This maps workflow
roles; it does not assert equivalent capabilities or change the active parent
model. If a mapped model is unavailable, disclose that before substituting.
