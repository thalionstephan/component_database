---
name: decision-artifact
description: >
  Build the Nazara project owner's decision page: an interactive claude.ai Artifact on which the owner
  answers open decisions, one card per decision with why it is needed, exactly which elements are affected
  and where, measured facts, a worked example, mutually exclusive options with their consequences, a
  recommendation and what happens after the answer; answers save per item in the page's database and are
  read back afterwards. Use it whenever the session must put two or more open decisions to the owner at
  once, or one decision that needs the affected-element detail; when the user asks for a decision page,
  questionnaire, answer form or "let me decide"; when earlier answers asked for exactly which elements are
  affected (a follow-up page); and when the owner says a decision page is answered. Not for a quick
  question (ask it in the chat), nor for what the code or the master documents already settle.
---

# The owner's decision page

A decision page works when each card answers every question the owner would otherwise send
back. The first plan decision page (2026-10-08, 29 items) came back with seven answers reading
"tell me exaactly which elements are affected and where and why in the most detail" and one
reading "tell me exactly which master is dupliacted" (the owner's words as typed). Each of those
is a round trip the card could have saved. A second failure: one answer chose option (a) while
its note described a different rule, which happens when options are not precise. This skill
prevents both.

The page is a working tool, not a master document. Its answers are recorded in the master
documents afterwards (the `master-documents` skill); the page is never where a ruling lives.

## 1. Choose what goes on the page

- **Only what the owner must decide.** Open rows of `CONSOLIDATED_PLAN.md` §9, the open
  questions of a review, an audit or a specification. Anything the code, a measurement or the
  master documents already settle, settle yourself and say so in the chat.
- **Nothing twice.** Rulings the reader needs in mind go into `RULED`, in the owner's words
  with the date, so they are not asked again.
- **Most blocking first.** Order the cards by what each one blocks. Keep a page to about eight
  cards; split a larger set by theme into several pages.
- **The plan's ids.** Chips carry the plan's ids (`D-AS`, `WP-7.15`), with the prefixes the
  plan's §9 introduction lists for ids from other documents (`FCS OD-5`, `LIB L-3`, `PMA Q-2`,
  `EMR Q-1`, `layout OD-n`). Item ids (`d3`, `d4-L3`) are the answer store's document ids. Keep
  them unique and stable, never reuse them, and use letters, digits and `_ - . ~ : @ +` only.
- **Facts read fresh.** Measure every count, name and location from the files today (read,
  grep, an offline `.slx` read). Never take one from memory, a summary or an older record. Date
  each.

## 2. The card content standard

Every card carries all of these. The page's author check refuses a card without any of the
required ones.

| field | what it must contain |
|---|---|
| `title` | The question in plain words, the way the owner would ask it. |
| `chips` | The plan's ids for it. |
| `blocks` | Which work waits on the answer, and what happens while it stays open. |
| `wrong` | Why a decision is needed: two to four plain sentences. Define every term on first use; no unexplained abbreviation. |
| `affected` | One row per concrete element the decision touches: library masters, blocks, signals, workbook rows, files, tests, documents. **element**: its exact name. **where**: model or block path, file and line, sheet with row and column, and the number of instances. **why**: what it does today and what each option changes in it. For duplicates, name both members of every pair. |
| `facts` | Measured facts with date and source. Numbers re-measured, never copied from a record. Assumptions marked as assumed. |
| `example` | One worked scenario with real names and numbers that shows how the options differ in practice. A concrete example beats an abstract question. |
| `depends` (when it applies) | How this answer interacts with another card: "if you choose (a) here, card 5 falls away". |
| `items[].options` | Two to four options, mutually exclusive, each one decision only. `label`: short. `desc`: what it means. `then`: what changes where, which work packages follow, effort and risk, what it rules out. At most one `rec: true`, with its reason in `desc` or `then`. Something else is always possible through the note. |
| `items[].note` | A specific question for the note: which value, which date, anything else? |
| `after` | What will be done with the answer: which master document and which work package change. |
| `sources` | The files and master sections the facts were measured from. A record is named only as where a question came from. |

**Similar sub-decisions** (twelve library defects, four audit questions) go into one card as a
`group`. Each row has its own `id`, a short `label`, the question `q`, a `meta` line, `blocks`,
its `affected` rows and `rec`. `rec` is the recommendation, or why there is none ("No
recommendation: only you know the design value"). Each row also has segmented options:
`accept` / `other` / `later`, or specific values such as `bara` / `mbar`. Group rows are where
the first page was too thin, so the author check requires `blocks`, `affected` and `rec` on
every row.

**Writing.** Plain, active, short sentences, in the owner's terms and with units. The
recommendation is labelled as yours ("my recommendation, not a ruling"). No filler phrases; no
fact without a date or source.

## 3. Build and publish

1. **The Artifact tool's order.** Call its `quickstart` first (intent `other`); it brings the
   page-design guidance. Then load `artifact-capabilities`, because the page uses the `db`
   capability. Check the template's calls against the contract that skill names:
   `claude.use("db")`, `db.doc("answers/<id>").set(...)`,
   `db.collection("answers").onSnapshot(...)`, and the rejection codes `invalid_argument`
   (a viewer who may not write) and `unavailable` (retried once). Change the engine only if the
   contract changed.
2. **Fill the template.** Copy `template.html` from this skill's folder into the session's
   scratchpad, never into the repository.
   - Set `<title>` to a name of two to four words ("Nazara Plan Decisions", "Library Defect
     Decisions").
   - Fill `PAGE`, `RULED` and `DECISIONS`, replace every `‹…›` placeholder, and remove the
     sample card.
   - Leave the engine as it is.
3. **The author check.** A red "Author check" box at the top of the page lists anything
   missing or malformed:
   - a required field, or an affected row without element, where or why;
   - an option without `desc` or `then`, fewer than two or more than four options, repeated
     option values, a value other than letters, digits and `_`, or the value `note`;
   - more than one recommendation;
   - a duplicate id or card number, or an id with a character the store refuses;
   - a `‹…›` placeholder or the sample card left in the page.

   Take the one preview the session offers. Without one, take one local look at the
   scratchpad copy: `msedge --headless=new --dump-dom file:///<copy>` shows whether the box is
   hidden. Fix every point it lists in one pass, then publish.
4. **Publish** with the Artifact tool: `file_path`, `icon: "checklist"`, a one-sentence
   `description`, `capabilities: {"db": {}}`.
5. **One functional pass**, as the capabilities skill asks: `ArtifactData` `list` on the
   collection `answers`, which is empty on a new page. Optionally, write one probe document,
   read it back and delete it (pass the version the write returned as `if_version`). Tell the
   user in one line what you exercised.
6. **Hand it over.** Give the user the link and one line on what the page asks. Record the URL
   in a reference memory note: the page's name, the URL, the collection `answers`, the item ids
   and the date. The master documents never carry the link; they will carry the answers.

## 4. Reading the answers

When the owner says they answered, or pastes the "Copy as text" block, read the store:
`ArtifactData` `query` (or `list`) on the collection `answers`. Each document holds:
- `choice` and `choice_label`;
- `choice_text`: the chosen option's label, desc and then, as the owner saw them;
- `recommendation`: the row's recommendation, or the card's recommended option;
- `note`, `question`, `decision` and `updated_at`.

If a paste and the store both exist, check that they agree. The store is the record unless the
owner says otherwise. For a page built before these fields existed, read the page itself
(Artifact `read`) to quote what an option or an "accept" meant.

Classify every item before acting on any:

| what came back | reading |
|---|---|
| a choice | ruled as chosen |
| a choice and a note that refines it | ruled; record the choice and the note verbatim |
| a choice and a note that says something else | **not ruled**: say exactly where the two differ, and ask. On 2026-10-08 the owner chose "Attribute the role windows to the physical stacks" and noted "So once there is a measurement of current the physical stack is running"; the windows count the open-circuit checks, where no current flows. |
| a note and no choice | the note is the answer; quote it, and confirm your reading if it can be read two ways |
| "other" with an empty note | open; ask what the owner wants instead |
| a note asking for more detail, such as which elements are affected and where | not decided: investigate, then answer with a follow-up page held to §2 |
| "later" | open, with the owner's word and date |
| nothing | open |

Show the user one compact table, each item with your reading and where it will be recorded,
followed by the questions you need answered. Then record the rulings with the
`master-documents` skill (REQUIREMENTS X-19):
- requirement rows in `REQUIREMENTS.md`, with the owner's words verbatim (typos and choice labels
  as given), quoting the accepted option or recommendation from `choice_text` or
  `recommendation`, dated, with the ADR-7 class and level;
- the plan's §9 row closed with one done line naming those requirement ids;
- the work packages that change;
- the documentation's **[APPROVED ARCHITECTURE]** statements, and an ADR record in the register
  only for an architecture decision with alternatives and consequences.

When several sessions share one page, agree with the user which session records what.

An answered page is not edited afterwards: the answers stay where they were given. Questions
that follow go on a new page.

## 5. The data the template expects

```js
const PAGE = { meta: "CONSOLIDATED_PLAN.md · owner decisions · 2026-10-08",
               title: "…", lede: "…" };
const RULED = [{ label: "Per-stack overrides (EMR Q-2)", text: "\"…the owner's words…\" (2026-10-08) → WP-7.18a" }];
const DECISIONS = [{
  n: 1, id: "d1", title: "…", chips: ["D-AS", "WP-7.15"],
  blocks: "…", wrong: "…",
  affected: [{ element: "`…`", where: "`…` (N instances)", why: "…" }],
  facts: ["… (measured 2026-10-08, `…`)"],
  example: "…", depends: "…",
  items: [{ id: "d1", note: "…", options: [
    { v: "a", label: "…", desc: "…", then: "…", rec: true },
    { v: "b", label: "…", desc: "…", then: "…" } ] }],
  after: "…", sources: ["`CONSOLIDATED_PLAN.md` §9 D-AS, read 2026-10-08"]
}];
```

Text in `backticks` renders as code. The template's comments show the group form.
