# model_viewer (WP-MV1)

Licence-free viewer for GT-SUITE models: redraws the map from the model's `.dat` and shows
the results stored in its `.glx` (case results as a table, time signals as plots). No
GT-SUITE, no GT-POST. User guide: `DOCUMENTATION.md`, Tab 7. This file is for developers.

Run: `python -m model_viewer [file.dat|file.glx] [--cache-dir DIR] [--no-keep]` (from the
toolbox root), or the "Model Viewer" tab of the toolbox.

## Module map and public API

| Module | Public API |
|---|---|
| `core/dat_layout.py` (stdlib, no Tk) | `read_layout(dat_path) -> ModelLayout` (`parts`, `links`, `containers`, `ports`, `constants`, `cases`, `circuits`, `problems`; methods `parts_in`, `links_in`, `children`, `links_of`); dataclasses `Box`, `Param`, `Part`, `Link`, `BoundaryPort`, `Container`, `CaseSetup`; `GRID_PX = 20`, `SIZE_PX = 10`. Raises `FileNotFoundError`, or `ValueError` without a PartsList; malformed lines go to `problems`. |
| `core/results.py` | `ModelResults(glx_path, part_names, cache_dir=None, keep=True)` (context manager): `cases()`, `case_results(part)`, `signal_names(part)`, `series(part, name, case)`, `has_results(part)`, `skipped`, `close()`. Also `unit_text`, `unit_category`, `EXCLUDED_NAMES`, `CaseInfo`, `ResultValue`. |
| `core/discovery.py` (stdlib) | `find_models(root, cancel=None) -> list[ModelEntry]`, `glx_for_dat(dat) -> Path | None`. |
| `core/gt_units.py` | Re-export of `toolbox/gt_units.py` (`UNITS = {unit id: (unit name, category name)}`, 753 ids; Python so the whitelist-tracked repository carries it). |
| `gui/viewer_window.py` | `open_viewer(master, dat_path, glx_path=None, cache_dir=None, keep=True) -> tk.Toplevel`. Classes `ResultsWorker`, `MapCanvas`, `PlotArea`, `SidePanel`, `ViewerWindow`. |
| `gui/symbols.py` | `symbol_for(template) -> Symbol(kind, category, glyph)`, `draw_symbol(canvas, symbol, x0, y0, x1, y1, tags, scale)`, `draw_legend_swatch`, `CATEGORY_ORDER`, `CATEGORY_COLOURS` (outline, fill), `LEGEND_SAMPLES`. Own vector symbols by GT template name: exact name, then rules (Check → check valve, HeatExchanger/`Hx…Main|Secondary`/MatrixHx → heat exchanger, Pipe/FlowSplit/Boundary/… prefixes, *Valve*, Throttle, Orifice, heat, compressor/turbine), else generic. Template names verified in GT 2026 `templates.json` (WP-MV2). |
| `gui/palette.py` | The one diagram palette (colours, fonts, selection `#1565C0`, D-RF-5), built on `gui/style.py`; `symbols.py` and `viewer_window.py` take their colours from it. |
| `__main__.py` | The standalone launcher. |
| `../gui/tabs/model_viewer_tab.py` | `ModelViewerTab(master, app)`, `resolve_pair(path) -> (dat, glx | None)`. |

Reused, never edited here: `toolbox/glx_db.py` (`open_glx`, `GlxDb`, `UNIT_NAMES`, `TimeSeries`;
`write_results/Pipeline/Results_Extraction/glx_sqlite.py` re-exports it), `toolbox/gt_files.py`
(`find_files`, `DEFAULT_PRUNE`) `toolbox/gt_dat.py` (the `.dat` parser) and `sensor_topology.py` (`dat_for_glx`, used by the tab).

## `.dat` facts the parser relies on

Plain text, encoding from the `| ENCODING:` header (read by `sensor_topology._read_text`).
Sections start with a line `Name ----...`; a body ends at the next header or `|===` banner.

- **CircuitsList**: lines `<n> <Category> "..."`. The category gives the wire kind: Flow ->
  `flow`, Mechanical -> `mechanical`, Control -> `signal`, anything else the lower-cased
  word. A link without a known circuit falls back to its template name (`Sensor` /
  `Actuator` / `Control` -> signal; `Rigid` / `Shaft` / `SpeedBoundary` / `Torque` ->
  mechanical; else flow).
- **PartsList** columns: `PART# GEODATA TEMPLATE OBJECT NAME {CIRCUITS} OVERRIDES`.
- **SystemMap** columns: `PART# GEODATA TEMPLATE OBJECT CMP1 CMP2 NAME {CIRCUITS} OVERRIDES`.
  A connection id can repeat (one sensor feeding several receivers): every line is its own
  `Link`, key `id#n`.
- **CMP** = `part.port`; the port may be missing.
- **Bend line**: an optional line `|![(x,y)(x,y)][(x,y)]` directly under a connection line,
  in pixels. First bracket = from CMP1 to the connection icon, second bracket = from the
  icon to CMP2. Anything but two brackets goes to `problems`.
- **GEODATA** = four 3-digit numbers `XXXYYYWWWHHH`. Fitted against the bend points: centre =
  (X*20, Y*20) px, size = (W*10, H*10) px. `001001001001` = no icon (phantom / unit-control
  connections) -> `icon=None`.
- **Names**: a part inside a compound is `Sub!Part`; `Part.label` is the last `!` segment.
  The result database uses exactly the `.dat` NAME as `partid`.
- **Subassembly XML**: after `|===SUBASSEMBLY SPECIFICATIONS`, an XML document up to the next
  `|===` line. Elements used: `<main><part id/></main>`; `<sa-component center_x center_y id
  name sa_id size_x size_y/>` (the compound's box on its parent map); `<subassembly id level
  name pa_id size_x size_y>` with `<part id/>` members and `<part-sa-connection center_x
  center_y comp_id id main-connection-id name size_x size_y/>` boundary ports
  (`pa_id="0"` = parent is main); `<annotations>` are ignored. Missing or invalid XML puts
  everything on the main map and is reported in `problems`.
- **Membership rule** (part): the subassembly `<part>` lists first, else the name prefix
  before the last `!` if it is a subassembly name, else main (`<main>` may be empty although
  top-level parts exist).
- **Link rule**: the XML `<part>` list; else both end parts share a container; else the
  `Sub!` name prefix; else main. The second step catches phantom / control links that the
  file stores without a prefix although both ends live in one compound.
- **Main map size** = content extents + 100 px margin.
- **Parameter blocks**: `Parameter_Constants ... End` holds for all cases; one
  `Parameters ... End` block per case, in case order (block N = case N). Lines are
  `Name=value unitDef=.. unitUser=.. label="..."`; the unit is `unitUser`, else `unitDef`. A
  first line without `=` is the case label (`???` = none -> "").

Not in the file and so not drawn exactly: port positions. Wires attach at the box edge.

## `.glx` facts used (through `glx_sqlite`)

- `tblcaserlt`: case results (value and unit id per part, name, case). `tbltimerlt`: time
  signals, stored as Java `float[]` blobs (decoded by `glx_sqlite.decode_java_array`).
- The time axis of a signal is the `time` row of the circuit the part belongs to, found
  through the circuit mapping (`tblpartcircuitmap*`, `tblcircuitinfo`); `TimeSeries.circuit`
  names it. A part without a circuit or a circuit without a `time` row is recorded in
  `skipped`.
- Cases: `GlxDb.cases()` (from `tblsimulationcase`); when that is empty (2032.glx) the case
  numbers come from `SELECT casenumber FROM tblcaserlt UNION ... tbltimerlt`, labels from
  `tblgpcase.label` unless empty or `ign` -> "Case N".
- Descriptions: `GlxDb.rlt_labels`, which only knows user result lists (`RLTCreator` / `Res`
  parts); other results have an empty description.
- Filter: only parts and connections named in the `.dat` are queried, and names in
  `EXCLUDED_NAMES` (`results.py`) are dropped: solver and bookkeeping values, not physics.
- Opening a large GLX extracts its database into the cache (minutes the first time), so
  `ModelResults(...)` must be built in a worker thread. Its SQLite connection belongs to
  that thread: the viewer's `ResultsWorker` creates it and makes every later call.

## Units

`results.unit_text(id)` is `toolbox.gt_units.unit_text`: the toolbox spelling table `UNIT_NAMES`
first (keeps "°C" for 34), then GT's 753 ids (`toolbox/gt_units.py`, copied from GT 2026
`units.json`; `core/gt_units.py` re-exports them), else the id as text.
`unit_category(id)` gives the GT category name or `""`. The runtime never reads the GT
install.

## Tests

From the toolbox root:

```
.venv\Scripts\python.exe -m pytest tests/test_model_viewer_layout.py tests/test_model_viewer_results.py tests/test_model_viewer_discovery.py tests/test_model_viewer_gui.py tests/test_model_viewer_tab.py
```

`layout`, `results` and `discovery` are hermetic (synthetic text and a tiny SQLite `.glx` in
`tmp_path`); their real-file tests use the 2032 / PV_2221 models and skip when absent. `gui`
and `tab` need a Tk root and skip where Tk cannot start. See `tests/README.md`.
