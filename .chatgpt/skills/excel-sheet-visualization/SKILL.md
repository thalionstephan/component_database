---
name: excel-sheet-visualization
description: >
  Draw any sheet of MeOH500-OPS-Nazara_V06.xlsm as a readable diagram — the state
  flow, the transitions, the actuator chart, the enable conditions, the shutdown
  process — in this project's fixed house style, using the excel_visualization tool
  rather than ad-hoc plotting code. Use this skill whenever the user asks to see,
  draw, visualize, graph, chart, diagram, map or "make readable" anything that lives
  in a workbook sheet, and whenever they ask for a state graph, a state flow, a
  transition diagram, a flow chart of the operational strategy, or a picture of how
  the power unit moves between states — even if they do not name a file, a sheet or
  a tool, and even if they just say "show me how this works" about sheet content.
  Also use it when asked to re-run, refresh, regenerate or update an existing
  drawing after the workbook changed, when asked to add a new kind of sheet
  drawing, or when a drawing's labels, colours, layout or findings list need
  changing. Do NOT use it for Simulink model layout, Stateflow chart geometry, or
  for reading sheet values without drawing them.
---

# Drawing a workbook sheet

The tool is `02_python_automation/excel_visualization/`, documented in
`PROJECT_DOCUMENTATION.md` §7.12. It reads a sheet and writes a self-contained
HTML page with an inline SVG, plus a standalone `.svg`, into
`excel_visualization/rendered/`. A drawing of the operational strategy is
project documentation and belongs in version control — but the tool and its
output are **not committed yet** (`git status` shows the whole directory as
untracked), so there is no tracked copy to diff a drawing against today. Do
not tell the user a drawing is "unchanged since the tracked copy"; there isn't
one.

## Regenerating an existing drawing

This is the common case — the owner changed the workbook and wants the picture
to match.

```bash
cd 02_python_automation
D:/sw_nazara_500kW/.venv/Scripts/python.exe -m excel_visualization.run_view state_flow --pu 1
```

Always the repo venv, never a bare python. One run answers the whole request:
it prints the two paths, the counts, every finding, and a line naming the
workbook it read with its timestamp and whether Excel is holding it open.

**Read the findings out to the user — all of them, every run.** They are the
part of the output a person has to act on, and a regeneration that reports new
ones has discovered something about the workbook. "Nothing changed since last
time" is not an answer to "tell me if the tool spotted anything wrong". Quote
them from the printed output rather than re-deriving them: they come from the
same read that drew the page, so a second pass can only disagree with your own
deliverable.

Exit code 1 with `label collisions — nothing written` means the layout broke:
some name or condition grew and no longer fits. Do not reach for
`--allow-overlap` to make it pass; that flag exists only to look at what moved.
Fix the placement, then re-run until it is clean. Note that a collision run
returns before the findings are printed — if you need to read them out while
the placement is still broken, `--allow-overlap` is how.

**One check, not six.** `tests/test_excel_visualization.py` already asserts,
against the real workbook, that the page carries its charset, its print block
and all three theme blocks; that the standalone `.svg` is well-formed XML with
a `viewBox`; that every transition row the sheet declares is drawn exactly
once; and that the drawing reports the workbook faults it found. The runner
separately refuses to write a drawing whose labels collide. If you want
assurance, run that one file — do not hand-verify any of those properties
again. Do **not** grep the rendered SVG for leftover `[brackets]` either: a
name nothing defines is *supposed* to keep its brackets and appear in the
findings, so that grep fails a correct drawing.

The one number to take from the printed output rather than assume is the box
count. The suite only asserts more than 50; the sheet declares 63, so read the
number the run printed and say it. A different number is a real finding.

## When the user says the workbook changed

Check it — never take the claim, and never report a refresh you did not see.
Check it cheaply, and in the direction that can come out "no".

The workbook has **one home**, the project root; `--workbook` is the only other
door. Do not search Desktop, Downloads, Documents, OneDrive or the MATLAB
folder for another copy — there is no second copy to find.

A timestamp is not evidence of an edit. The mtime says when the file was last
*written*, and a save that changed nothing rewrites it, as does
`materialize_pu_workbook`. `git diff` says the file differs from the last
commit, not that it differs from what the user saw this morning. Neither can
confirm "I renamed some states this morning", and an mtime of today is the
easiest way to talk yourself into agreeing with a false premise.

What can answer it is the content the run already read. The drawing carries
every state name, and the findings are content-level facts about the sheet. So
answer with what the sheet says *now* — name the states in the area they claim
to have changed, and let them confirm. If those are not the names the run read,
say so plainly: the premise being wrong is the most useful thing you can tell
them.

If the run's `source` line reports a `~$` lock file, Excel has the workbook
open and anything unsaved is invisible to every reader here — that is the
likeliest reason a rename "did not land". Worth one sentence to the user, not
an investigation.

## What makes a drawing right here

These are the decisions already made. Follow them rather than re-deciding, so
the fifth drawing still looks like the first.

**Names, not numbers.** The workbook joins its sheets on keys like `2/4/3`. A
graph of keys is unreadable. Every box carries the human name from the sheet,
with the key small in the corner and toggleable away.

**Values, not parameter names.** A guard reads `TT_RX_T_102 < 300 degC`, never
`TT_RX_T_102 < [pux_cond_temp_warm_start]`. The question a reviewer is asking
is whether 300 is correct, and the name cannot answer it. A name nothing
defines keeps its brackets and becomes a finding — never invent a value.

**Group by the key, caption with the name.** The sheet's free-text header rows
can disagree about what one group is called; the number is what the machine
joins on. Group by the number, title with whatever names were found, and
report the disagreement.

**Findings are part of the deliverable.** A drawing that silently skips what
it cannot read is worse than no drawing, because it still looks complete.
Collect every inconsistency into `Findings` while reading and let the page
print them under the diagram. The present state flow surfaces eight, including
a term listed twice in one OR chain and a state with no way out.

**The drawing measures itself.** `Diagram.overlaps()` checks every edge label,
band title and group title against the boxes, against each other, and against
its own lane. The runner refuses to write a drawing that collides. When you
add placement code, make sure the thing you placed is covered by that check —
titles went unmeasured at first and a 64-character name hung over its band
while the check reported zero.

**Paper is a real output, and the page is not yet a handout.** The page has an
`@media print` block (A3 landscape, screen furniture hidden) and the standalone
`.svg` is the large-format route. Be honest about what each one gives: the
print block scales all 4689 px of the drawing onto 404 mm of printable A3
width, so condition labels set at 11 px land near **2.7 pt** and state names
near 3.2 pt. The whole drawing does fit on the sheet — it is a reference copy
that rewards a magnifier, not something to hand round a table. A0/A1 from the
`.svg` is the readable print.

So when someone asks for something to print and hand round, say which of those
two they are getting and what it will look like at that size. If they need
paper they can read at a table, name in one sentence what the request needs
that the page does not do, and **ask before building it** — a handout
generator is an hour of work and a second thing to keep in step with the
sheet, and the owner can answer in five seconds. After a yes, build it on
`state_flow._read_states` / `_read_transitions` / `ConditionRenderer` and the
shared `Findings`, never a second parse of the workbook: the values only exist
after `ConditionRenderer`, so a fresh parse gives you parameter names instead
of numbers.

**One accent, one semantic red.** Drafting blue for paths that leave the
normal sequence; red reserved for the emergency path and spent nowhere else.
Colours live in `house_style.py` only — a view supplies content, never a hex
value. Three themes: bare `:root` carries the complete light palette, the
`prefers-color-scheme` block is guarded against an explicit light choice, and
`[data-theme]` wins over both.

## Adding a new sheet view

One module, and it inherits the look.

1. Write `excel_visualization/views/<name>.py` with
   `build(workbook_path, pu, findings) -> ViewResult`.
2. Register it in the `VIEWS` dict in `views/__init__.py`. The CLI picks it up
   with no further wiring.
3. **Read through the project's existing readers**, never a fresh `openpyxl`
   parse. `ActuatorStateTableReader` for the state columns,
   `ConditionSheetReader` for any `Expr/Link` chain (the `EnableConditions`
   sheet has the same shape), `common.expression.parameter_cells` for
   parameter cells, `common.excel.sheet_names` for the sheet name. A drawing
   is used to review the sheet, so it has to agree with what the generator
   believes the sheet says — by construction, not by coincidence.
4. Reuse `expression.ConditionRenderer` for anything condition-shaped, and
   `diagram.ColumnStack` for anything that stacks into lanes.
5. Add tests to `tests/test_excel_visualization.py`, including one that builds
   the view against the real workbook and asserts `overlaps() == []`.
6. Add a row to `PROJECT_DOCUMENTATION.md` §7.12 and regenerate the output.

## When the user wants something this tool does not do

Say so and offer the nearest thing, rather than quietly writing a one-off
script beside it. A scratchpad drawing cannot be re-run when the workbook
moves, is covered by no test, and gives the next drawing nothing to inherit —
which is exactly why this tool exists. If a genuinely different kind of
picture is wanted, a new view is usually a short module.

Two things that are explicitly *not* this tool's job: Simulink block layout
(that is `common/layout/` and the finalize pass) and Stateflow chart geometry
(that is `manager_creator/core/chart_geometry.py`).
