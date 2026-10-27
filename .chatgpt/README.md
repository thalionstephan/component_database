# ChatGPT / Codex project context

This folder provides local skills and persistent notes for this checkout.
Project guidance lives in `.chatgpt/AGENTS.md`, as requested by the user.
Paths in that file are relative to the repository root. When starting a session
from the repository root, explicitly ask Codex to read `.chatgpt/AGENTS.md`;
this nested location is not automatically loaded as root-level guidance.

- `skills/decision-artifact`, `skills/excel-sheet-visualization` and
  `skills/master-documents` are junctions to the canonical skill folders in
  `99_documentation/03_code/02_skills/`.
- `skills/ai-development-workflow` is a junction to the existing local skill in
  `.claude/skills/ai-development-workflow/`. It depends on that local folder.
- `memory/` is a junction to the existing shared project memory in
  `99_documentation/03_code/03_documentation/00_memory/`. Its owner-request-only
  use rule remains in force. Its index is generated, not hand-edited.
- `MEMORY.md` contains short Codex session notes and user preferences.

Editing a file through a junction edits the original shared file. Do not keep
independent skill copies. The junctions are local and must be recreated on a
fresh checkout. `.chatgpt/skills/` and `.chatgpt/memory/` are ignored by git to
avoid tracking shared files twice; this README and session notes can be tracked.

Shared skills may refer to Claude-specific models or tools. Apply their relevant
project guidance with available capabilities and disclose any material gap.
The user-approved model mapping is maintained in `.chatgpt/AGENTS.md`:
Opus -> `gpt-6-luna` at medium effort; Sonnet -> `gpt-6-sol` at medium effort.
