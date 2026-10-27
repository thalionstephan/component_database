---
name: master-documents
description: >
  Keep the Nazara project's three master documents complete, current and unambiguous, so that they
  are the only source of truth: the Documentation (the documents in 99_documentation/03_code/03_documentation/
  that 00_DOCUMENTATION_STANDARD.md §2 registers: 00–10, PROJECT_DOCUMENTATION, NAMING, CROSS_ACTOR_SIGNALS),
  the Requirements (04_requirements/REQUIREMENTS.md with TEST_REQUIREMENTS.md) and the one Plan
  (01_plans/CONSOLIDATED_PLAN.md). Use it every time the project's truth changes: a work package
  implemented or verified, an owner ruling or an answered decision page, a specification, side plan,
  review or record written or revised, a measurement that contradicts a document, before any commit or
  push, and whenever the user asks to update, consolidate or sync the documentation, the requirements or
  the plan, even if they only say "update the docs". Not for code changes that alter no documented fact.
---

# Keeping the master documents the only truth

## The rule: REQUIREMENTS X-12 to X-20 (the owner, 2026-10-08)

The owner's rulings are recorded as requirement rows X-12 to X-20 in `REQUIREMENTS.md` §10, each
with the owner's words verbatim and dated. Read them there before acting; in short:

- **X-12** Only the Documentation, the Requirements and one Plan are valid and true. Each holds its
  content itself, without links; side plans that must be kept are consolidated into the plan; the
  results of implemented work update all three ("only what is written in these files is valid and
  true dont use links").
- **X-13** The Documentation is the set registered in 00 §2. WP-D.8 lifts every still-valid
  statement of `PROJECT_DOCUMENTATION.md` into 02 or 03 before it becomes a record.
- **X-14** Live text keeps only the current state; history stays in git and in the records.
- **X-15** The ADR register and the review log may name the records they reviewed, as evidence
  of their day; the plan's dated sections may not.
- **X-16** No banner is added to a record or an old plan; the banners they already carry stay,
  because a committed record is never edited. A record not yet committed goes in as written,
  banners included; only text written into it to carry out these rulings is taken out first.
- **X-17** Of the documentation, a commit holds the masters; the tooling committed with the code
  (`CLAUDE.md`, the READMEs, the skill definitions, `CHANGELOG.md`); each record once, as frozen
  evidence; and the generated views, rendered before the commit ("always render bevore a commit
  and commit them"). Code, models, workbooks and configuration are committed as before. A
  committed record is never edited, and one edited afterwards is restored to its committed text; a
  record that is no longer needed may be removed later ("commit them once and when we dont need
  them anymore we can remove them").
- **X-18** No change adds a link; the existing ones are removed by WP-D.11. One exception: WP-D.7
  leaves a one-line pointer for each section it moves out of the plan.
- **X-19** Open decisions live in the plan's §9. A ruling becomes requirement rows, the owner's
  words verbatim and dated as the reason, and the §9 row closes with one done line. The ADR register
  keeps the ADRs; its table of dated rulings takes no new rows.
- **X-20** A package whose gates (plan §3 rule 11) are met leaves §7; one line stays in the done list (id,
  date, commit).

What follows for every change:
1. Only the masters count. `records/` and `implemented_plans/` are evidence, never instruction. A
   ruling recorded in the requirements wins over older plan text until the plan is updated (the
   session's reading, flagged in X-19).
2. A master holds its content itself, never a pointer to a side document for that content.
3. Whatever a side document holds that must be kept goes into the masters before the commit. The
   side document itself is committed once as a frozen record: never edited, never given a banner.
4. Live text keeps only the current state; the dated logs keep their history (see below).
5. Every implemented result updates all three masters.

## The three masters

| master | files | holds | never holds |
|---|---|---|---|
| Documentation | in `99_documentation/03_code/03_documentation/`: `00_DOCUMENTATION_STANDARD.md` … `10_CONSISTENCY_REVIEW.md`, `PROJECT_DOCUMENTATION.md`, `NAMING.md`, `CROSS_ACTOR_SIGNALS.md` | the system as built, **[IMPLEMENTED]** with evidence; what the owner approved, **[APPROVED ARCHITECTURE]**; the dated rulings (`08_ADR_REGISTER.md`); the dated review log (`10_CONSISTENCY_REVIEW.md`) | work items; requirement wording |
| Requirements | `99_documentation/03_code/04_requirements/REQUIREMENTS.md`; `TEST_REQUIREMENTS.md` beside it | what must be true and why: one row per requirement (`id \| requirement \| implemented today \| open on top \| status`, status MET / PARTIAL / OPEN / BLOCKED), the owner's reason quoted with its date; the test specification (suites, cases, expected values, mutations, acceptance) | plans; history |
| Plan | `99_documentation/03_code/01_plans/CONSOLIDATED_PLAN.md` | work packages with the fields plan §3 asks of each (lineage, anchor, change, deletes, blast radius, verify, effect on the remaining workflow, run, passes while wrong) and their status; the open decisions (§9); open topics; recommendations; designs not yet built, with their build steps | the design and behaviour of what is built (→ documentation); the reason for a requirement (→ requirements) |

Not masters: `03_documentation/records/` and `01_plans/implemented_plans/` (evidence: committed
once, never edited, X-17), `11_DOCUMENTATION_ARCHITECTURE_REVIEW.md` (a record since ADR-6),
scratchpads, side plans and specifications until they are consolidated, review and audit
reports, decision pages, and assistant memory. `CLAUDE.md`, the READMEs, the skill definitions
and `CHANGELOG.md` are committed with the code but are not masters either; none of them may hold
a project fact the masters lack (X-17).

**The dated logs.** The ADR register and the review log 10, each as a whole, keep their history
and may name the records they reviewed, as evidence of their day (X-15).
The plan's dated sections (§12, §14–§20, §22, §23) do not: their mentions of records are
cleaned like live text (WP-D.11). A dated log is never the only home of a fact a reader needs
today.

## Settled on 2026-10-08

The seven questions this skill carried were answered on the decision page "Master Document Rules"
and are recorded above: the Documentation set (X-13), dated logs (X-15), what a commit holds, the
two edited records and, asked later the same day, the generated views (X-17), links (X-18), decisions (X-19) and finished packages (X-20). The
answers of the morning page "Nazara Plan Decisions" (d1–d5, d6d) are not yet recorded; record them
the same way (X-19).

## Where each kind of change goes

| what happened | Plan | Requirements | Documentation |
|---|---|---|---|
| the owner rules, or answers a decision page (`decision-artifact` skill, §4) | the §9 row closes with one done line naming the requirement ids (X-19); the work packages it changes | **the one home of the ruling's words:** new requirement rows, the owner's words verbatim and dated as the reason, with the ADR-7 class and level (class A closes at L2 DECIDED, B at L3 SPECIFIED, C at L4 DEMONSTRATED); their status | **[APPROVED ARCHITECTURE]** where the architecture changes; an ADR record in 08 only for an architecture decision with alternatives and consequences; no new rows in 08's dated rulings table (X-19) |
| a work package lands | once its gates (plan §3 rule 11) are met, its block leaves §7 and one line stays in the done list: id, date, commit (X-20); drop what became unnecessary | status, "implemented today", "open on top"; the suite's result in `TEST_REQUIREMENTS.md` | **[IMPLEMENTED]** statements with evidence; banner, Version, Last Updated, Plan Version, Status |
| a specification or side plan is written and not done at once | a work package with the design to build, its steps and its open decisions (§9 rows) | its requirements (new ids in the file's scheme) and its test specification | the measured facts about what exists that it relies on; a **[PLANNED]** line in the architecture document it will change |
| a review, audit or record finds something | the work or the decision it implies | the requirements it changes | the facts, measured and dated, in the right document; an entry in 10 |
| a measurement contradicts a master | the plan's statement, if the plan states it (status lines, §9 facts) | statuses | the code is the fact: correct the statement; an entry in 10 |

When a work package lands, walk the Definition of Done: plan §3 rule 11's ten gates (REQUIREMENTS X-31; 00 §8
is their checklist form).

## How to write into a master

- **Content, not links.** Write the statement itself; never point to a side document for
  content ("see `records/…`", "as the specification says", "per the review").
  - Evidence citations are not links, and 00 §5 requires them: code as `` `path:NN` `` (only
    when read; the citation guard checks it), models by path, workbooks by sheet with row and
    column, tests by file, the Siemens manuals by page.
  - Masters refer to each other by stable id: requirement ids (`C-1`, `FCS-R-S`), work-package
    ids, §9 decision ids, ADR ids.
  - A section is cited with its number and heading ("plan §9, Owner decisions and edits"). When
    you renumber or move a section, sweep all three masters for references to it.
- **One home per fact.** Before adding a fact, grep the masters for it. When a fact moves,
  delete it at the old place in the same edit.
- **Current state only, in live text.** In the plan's §0–§13 and the other masters' running
  text, replace a superseded statement in place; no "was … now …". The dated logs keep theirs.
- **Tag and evidence every statement** (00 §4, §5): **[IMPLEMENTED]** with a file, model, test or
  measurement; **[APPROVED ARCHITECTURE]** with the ruling's date; **[PLANNED]** with a
  work-package id; **[OPEN DECISION]** with a §9 id; **[RECOMMENDATION]** with its reasoning. What
  is not known is written as "Information not available in current project artifacts."
- **The owner's words verbatim**, with the date: typos, choice labels ("Yes") and double spaces
  as given. Never paraphrase inside quotation marks.
- **Ids stay.** Never renumber an id unless the owner does; the plan's §9 marks some ids as
  proposals the owner may renumber. A retired requirement is struck through with its reason.
  Ids from other documents carry the prefixes the plan's §9 introduction lists (`FCS OD-n`,
  `LIB L-n`, `PMA Q-n`, `EMR Q-n`, `layout OD-n`); a run id `R-x` is not a rule id.
- **Flag judgment calls** in the text and in the reply. When two statements of the owner
  disagree, record both, name the difference and ask; never choose for the owner.
- **Recompute, don't retype.** Status counts and domain tables (REQUIREMENTS §0) are counted by
  a scratchpad script from the rows.
- **Headers** (00 §3, §7): Version, Last Updated, Plan Version, Status, and the WARNING banner's
  package list.

## Procedure

1. **Second session?** Look at the newest transcripts in
   `C:\Users\Stephan.Karmann\.claude\projects\d--sw-nazara-500kW\*.jsonl` and the files they
   edited recently. If another session is editing the same master, tell the user before
   touching it, and never overwrite its work.
2. **Read the sources in full**: the specification, the ruling, the record, the test output.
   Never work from memory or a summary. After a context compaction, recover a text from git or
   the transcript; never retype it.
3. **Inventory.** List every statement to carry, with its target master and section, in a
   scratch table. Nothing of substance may stay behind in a side document.
4. **Read each target section fresh**, immediately before editing it.
5. **Edit with anchored replacements**: the Edit tool, or a Python script in the scratchpad.
   - Write the script with the Write tool; heredocs eat backslashes.
   - Assert that each anchor occurs exactly once.
   - Check each file's line endings in Python with `newline=""` before editing, and keep them.
     `TEST_REQUIREMENTS.md` and `CROSS_ACTOR_SIGNALS.md` are CRLF today; Git Bash `grep`
     misreports this.
   - Never regenerate a whole master.
6. **Sweep.** Grep all three masters for every id, name, section and term you touched, and for
   the side document's file name. Fix each contradiction and each link your change touches.
7. **Verify.** From `02_python_automation/`, run the document guards and the tree check:
   ```bash
   D:/sw_nazara_500kW/.venv/Scripts/python.exe -m pytest -q tests/test_plan_citations_resolve.py tests/test_layout_rules_are_traced.py tests/test_layout_requirements_match_metrics.py tests/test_plans_compare_against_implemented.py tests/test_project_tree_is_clean.py
   ```
   The citation guard covers only the documents in its `DOCUMENTS` list; `CROSS_ACTOR_SIGNALS.md`
   is not among them.

   For a consolidation of more than a handful of statements, also launch an independent
   read-only review agent with the sources and the target sections. It checks:
   - completeness: every source item lands in a master;
   - fidelity: numbers, ids and quotes verbatim against the sources;
   - consistency across the three masters;
   - no links and no invented facts;
   - no over-claiming: done stays done, planned stays planned.

   Fix its findings and have it re-check.

   Review the content too. A consolidation copies a source's own errors faithfully: on
   2026-10-08 two mutation lists of a specification lacked a test case a later version had
   added.
8. **Log** a dated entry in `10_CONSISTENCY_REVIEW.md` (00 §9).
9. **Report to the user**:
   - what went where, one line per master;
   - the judgment calls;
   - the contradictions left for another session or the owner;
   - the side documents left untracked;
   - the owner's open questions.

## The commit gate

Before any commit or push, and only when the user asks for one:
- **What may be staged** (X-17): of the documentation, only the master documents, the tooling
  committed with the code (`CLAUDE.md`, the READMEs, the skill definitions, `CHANGELOG.md`), new
  records, once, as frozen evidence, and the generated views, freshly rendered; code, models,
  workbooks and configuration as before. A committed record that shows as modified is never
  committed again: report it, and restore its committed text once the user agrees.
- **Render the views** (X-17). Before every commit, render each generated documentation view and
  stage the result, even while its tool is untracked. Today that is the sheet drawing: from
  `02_python_automation/`,
  `D:/sw_nazara_500kW/.venv/Scripts/python.exe -m excel_visualization.run_view state_flow --pu 1`
  writes `excel_visualization/rendered/pu1_state_flow.html` and `.svg`. It refuses a drawing whose
  labels collide; never pass `--allow-overlap` for a commit. It reads the workbook in the working
  tree and writes nothing else: if that workbook has changes the commit leaves out, the drawing
  shows content the commit does not hold, so tell the user before staging it. WP-D.3's build joins
  once it exists. The tool itself is untracked until WP-0.5 commits it; say so in the commit
  report.
- **Nothing left behind.** Everything the change's side documents hold that must be kept is in
  the masters (step 3's inventory is complete).
- **Nothing dangling.** No staged file makes a tool read a file that is neither tracked nor
  staged: the lists a test or tool opens (such as `DOCUMENTS` in
  `tests/test_plan_citations_resolve.py`) and every `` `path:NN` `` citation the guard checks.
  Check each such path against `git ls-files`. On 2026-10-08 that list named nine untracked
  records, so committing it would have broken every clean checkout. A mention in prose breaks
  nothing; it follows X-15 and X-18.
- **A clean run.** Before a push, run step 7's guards in a throwaway checkout of the commit in
  the scratchpad, so that a file present only locally cannot hide a failure: `git worktree add
  <scratch dir> HEAD` with `GIT_LFS_SKIP_SMUDGE=1` set (the `.slx`, `.xlsx`, `.xlsm` and `.pdf`
  files are LFS objects and are not needed), then `git worktree remove <scratch dir>`.
- **Agreement.** The three masters agree with each other and with the code (step 6).

## Lessons already paid for

- **2026-10-07.** A specification rewritten from a summary after a context compaction invented
  details. Recover the text; never retype it.
- **2026-10-08.** The plan kept citing a record by section numbers that had since changed.
  Sweep for the side document's name and for every moved section after each consolidation.
- **2026-10-08.** The owner chose one option and wrote a note describing another. Record both,
  flag the difference and ask.
- **2026-10-08.** Measured facts about the existing chart sat in a work package. Facts about
  what exists belong in the documentation; the plan refers to them.
- **2026-10-08.** A guard's document list named untracked records. Check staged files against
  `git ls-files`, and run the guards in a clean clone before a push.
- **2026-10-08.** This skill first said records are never committed; the owner ruled the same day
  to commit them once as frozen evidence (X-17). Apply the requirement rows as they stand today,
  not a rule remembered from earlier.
- **2026-10-08.** The list of what a commit holds, written from the owner's answers, left out a
  kind nobody had asked about: generated views. When a rule lists kinds of files, check every kind
  the project already has against it.
