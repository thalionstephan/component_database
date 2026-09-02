# Component Database

GT-SUITE component models and the Python automation toolbox used to generate,
update and post-process them.

This repository intentionally holds **source files only**. Measurement data,
datasheets, CAD geometry and solver output live outside version control (see
[Whats tracked](#whats-tracked)), which keeps a clone small and portable.

---

## Repository layout

Components are grouped by type. Each component folder is keyed by its part
number (e.g. `007.002.0016`) and typically contains a standalone model plus an
external sub-assembly for use in a larger system model.

| Folder | Models |
|---|---:|
| `00_General` | 22 |
| `01_Pumps` | 43 |
| `02_Compressors` | 40 |
| `03_HeatExchangers` | 8 |
| `04_Valves` | 792 |
| `05_Filter` | 41 |
| `06_WaterSeparator` | 15 |
| `07_JetEjector` | 12 |
| `08_Blower` | 12 |
| `09_IndustrialBurner` | 1 |
| `10_Electrical` | 12 |
| `11_ExpansionTank` | 4 |
| `12_Controls` | 6 |
| `12_WaterDrainer` | 22 |
| `13_Tank` | 1 |
| `14_Humidifier` | 295 |
| `15_Sensor` | 10 |
| `16_Pipes` | 48 |
| `99_GT-Automation` | Python toolbox |

Three shared GT-SUITE libraries sit at the repository root:
`PipingComponentLibrary.gto`, `FluidProperties.gto` and `SpecialFlag.gto`.

A typical component folder:

```
01_Pumps/<vendor>/<part-number>/
├── 01_Standalone/            standalone model (.gtm)
├── 02_ExternalSubassembly/   reusable sub-assembly (.gtc / .gtsub)
└── 98_Data/                  datasheets, measurements  (NOT tracked)
```

---

## What's tracked

[.gitignore](.gitignore) uses a **whitelist**: everything is ignored by
default and only these are re-admitted.

**Tracked** — `.gtc`, `.gtm`, `.gtsub`, `.gto`, `.py`, `.md`,
`requirements.txt`, `*.ini`, `*.example`

**Not tracked** — measurement data and datasheets (`.xlsx`, `.pdf`, `.pptx`),
CAD geometry (`.step`, `.scdoc`), solver artefacts (`.glx`, `.out`, `.wrn`,
`.err`, `.dat`, `.log`), Python virtual environments, `__pycache__`, and AI
assistant state (`.claude/`)

Because the list is a whitelist, a new file type is ignored until it is
explicitly re-admitted. That is deliberate — it prevents large binaries from
being committed by accident.

```bash
# Why is this file ignored?
git check-ignore -v path/to/file

# Commit something ignored anyway (rare, be deliberate)
git add -f path/to/file
```

### Large binary documents

[.gitattributes](.gitattributes) routes Office and PDF files to **Git LFS** if
one is ever force-added, so it never bloats the git history. Run `git lfs
install` once per machine.

GT-SUITE files are XML but are marked `-text`, so their CRLF line endings stay
byte-exact on every platform. Without that, git would rewrite line endings in
files whose single lines run to 65,000 characters.

---

## GT Automation Toolbox

A Tkinter desktop app in
[99_GT-Automation/GT_Automation_Toolbox](99_GT-Automation/GT_Automation_Toolbox)
that automates repetitive GT-SUITE workflows: component creation, version
updates, result extraction, file cleanup and piping creation.

Full docs:
[DOCUMENTATION.md](99_GT-Automation/GT_Automation_Toolbox/DOCUMENTATION.md)

### Requirements

- Windows 10/11 (SolidWorks and Excel COM automation are Windows-only)
- Python 3.11+
- GT-SUITE 2026, with `GTIHOME` set to the installation root
- SolidWorks (only for the Piping Creation build step)

### Setup

```bat
cd 99_GT-Automation\GT_Automation_Toolbox

python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

copy settings.toml.example settings.toml
```

Then edit `settings.toml` and point the paths at your own installation.
`settings.toml` is **git-ignored on purpose** — it holds machine-specific
absolute paths, so each user keeps their own copy and it never causes merge
conflicts.

Run the GUI:

```bat
.venv\Scripts\activate
python gui_runner.py
```

Run the tests:

```bat
.venv\Scripts\activate
pytest
```

### Two dependency notes

`py4j` **must** match the gateway jar shipped with your GT-SUITE install.
GT-SUITE 2026 ships `py4j-0.10.9.7.jar` (in `%GTIHOME%\v2026\GTsuite\ext\libs\`),
which is why `requirements.txt` pins `py4j==0.10.9.7`.

`gtisoft` is **not** a pip package and must never be `pip install`ed. It is
loaded out of `%GTIHOME%\v2026\GTsuite\ext\gtsuite.jar` at runtime via
`sys.path.append(...)`, so it only needs a valid `GTIHOME`.

### Rebuilding the venv after moving or renaming the folder

A Python venv stores absolute paths, so it breaks if its parent folder is
renamed or moved. Recreate it rather than trying to repair it:

```bat
cd 99_GT-Automation\GT_Automation_Toolbox
rmdir /s /q .venv
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

`.venv/` is git-ignored, so this affects only your machine.

---

## Known issue: duplicate `12_` prefix

`12_Controls` and `12_WaterDrainer` share the numeric prefix `12`. Prefixes
`00`–`16` are otherwise complete with no gaps, so renumbering one of them
means either taking `17` or shifting everything above it. Left as-is for now
so that existing model paths keep resolving.

---

## Recovering the `.gtsub` sub-assemblies

The 60 `.gtsub` external sub-assemblies are **not** in the working tree, but
they are preserved in history at commit `cfbe99c`. To get them back:

```bash
git checkout cfbe99c -- '*.gtsub'          # restore all 60
git checkout cfbe99c -- path/to/one.gtsub  # restore just one
git show --stat cfbe99c                    # see everything in that commit
```

That commit also recovered 34 `.gtc` and 27 `.gtm` models that existed only
in the old Azure history and were absent from the initial import.
