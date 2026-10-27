# Codex session memory

## 2026-10-26 — User preferences

- The user requested a `.chatgpt` folder with reusable skills and memory, sharing
  the existing Claude skill files rather than duplicating them.
- The working repository is `D:\sw_nazara_500kW`.
- The user approved and requested persistence of the shared-skill model mapping:
  Opus -> `gpt-6-luna` with `medium` effort; Sonnet -> `gpt-6-sol` with `medium`
  effort. "Lunar" refers to Luna. The operational mapping lives in `.chatgpt/AGENTS.md`.
- The user requires AGENTS.md to live inside `.chatgpt/`, not at repository root.

## 2026-10-26 — Project orientation

- The repository generates Nazara methanol/hydrogen/fuel-cell power-unit control
  models from authored workbooks and Simulink libraries using Python automation.
- Main orientation documents are `PYTHON_AUTOMATION_DOCUMENTATION.md` and
  `SIMULINK_SOFTWARE_DOCUMENTATION.md` in
  `99_documentation/03_code/03_documentation/`.
- The root README contains older paths and parameter rules; verify details
  against current documentation, requirements, plan and implementation.
- `09_application/` contains PLC Commander supervisory application specifications,
  design and prototype work. Do not assume specifications are implemented.
- The initial orientation was read-only. No model generation or tests were run.

The project orientation notes are observations; user preferences above record
explicit user instructions.
