# FEAS exams: question/answer items by reading

The FEAS Berufsprüfung solution PDFs repeat the exam and print the official solution in red. Rules could not split
the many layouts reliably, so items are written by reading the colour-tagged text, then checked mechanically.

1. `uv run --with pdfplumber collectors/feas_parse.py <year>` writes, per language,
   `text/feas_exams/fachausweis/<lang>/<year>/<pdf>.txt`: one line per PDF line, `<tag> p<page> <text>`:
   - `Q` black = exam text (question, case, options, table rows)
   - `A` red = official solution (correct option, solution text, "Lösungsvorschlag", marking notes)
   - `X` black text with a red tick on the same line = the ticked option/row; under a column header such as
     "Richtig | Falsch" the line ends with `[[Falsch]]` = the column the tick is in.
   - `M` mixed line: black text with red parts marked `⟦…⟧` (amounts in a printed table row, a legal reference
     after a statement, gaps filled in a sentence). Copy text without the ⟦⟧ markers.
   and `benchmark/feas_items/<lang>/<year>/index.json`, which maps subject -> PDF file and tagged file.
2. A reader (Claude agent) writes `benchmark/feas_items/<lang>/<year>/items/<subject>.json` per subject.
   When the text is ambiguous (tables, ticks, columns), look at the page:
   `uv run collectors/feas_render.py <lang> <year> "<pdf file name>" <page>[,<page>] <scratch dir>` and read the PNG.
3. `uv run collectors/feas_items_check.py <year> [lang]` checks every item (schema, verbatim, coverage of red lines)
   and writes `items.jsonl` + `check.json`. Fix what it reports.

## Item format

`items/<subject>.json` is a JSON list, one object per question the candidate must answer, in exam order:

```json
{
  "number": "1.3",            // numbering as in the exam ("2", "4.1", "1.3", or "5.1-b" for an unnumbered part)
  "task": "1",                // task (Aufgabe/Tâche/Compito) number
  "task_title": "Unterstellung",
  "points": 1,                // points for this item if stated, else null
  "context": "…",             // case facts / instructions needed to answer, copied from the exam (task intro,
                              // "Ausgangslage", the person described in a numbered case); "" if none
  "question": "…",            // the question itself, copied from the exam (Q lines)
  "kind": "open",             // open | single_choice | multiple_choice | true_false | matching | table
  "options": [],              // choice/true-false/matching: the options as printed, in printed order
  "correct": [],              // the correct option(s) copied from options; true_false: ["Richtig"] / ["Falsch"] etc.
  "answer": "…",              // the official solution text (red), copied; for choice questions also any red
                              // justification ("Begründung", legal basis); "" if the solution is only the tick
  "notes": "…",               // marking notes copied from the red text: Korrekturhinweis / points per element /
                              // "auch korrekt" / accepted alternatives; "" if none
  "pages": [3],
  "issues": ""                // anything uncertain or broken ("solution table unreadable", "tick unclear"), else ""
}
```

Rules:
- Copy text exactly as printed: no paraphrase, no translation, no corrections, no added words. Keep line breaks as in
  the tagged file (you may join a word hyphenated at a line end). Drop only the tag and page prefix.
- Never put question text in `answer`, and never put solution text in `question`. Black = exam, red = solution.
- Every red line belongs to exactly one item (`answer`, `notes`, or `correct`). Headings like "Lösungsvorschlag" /
  "Proposition de solution" are not needed in `answer`.
- Choice questions: all printed options, in order, in `options`; the red/ticked one(s) in `correct`.
- True/false tables: one item per statement; `options` = the column headers (e.g. ["Richtig", "Falsch"]),
  `correct` = the column of the tick. A red legal reference after the statement goes to `answer`.
- Ticked tables (e.g. "in which state is the person insured: Schweiz / Deutschland / …"): one item per row-group
  (person/case); `options` = the printed choices, `correct` = the ticked one, red "Begründung" text in `answer`.
- Calculation and fill-in tables: the question text and the table's black row labels in `question`; the red values
  and calculation lines in `answer`, written as "label: value" lines when the table layout is lost (kind `table`).
- A question answered in several parts (e.g. "Koordinierter BVG-Lohn" and "Versicherter Lohn" for the same person):
  one item per answer field; the shared case text goes into `context` of each.
- Mixed lines (`M`): the ⟦red⟧ parts are solution. A red reference after a statement goes to `answer`, the
  statement to `question`. In fill-in sentences and table rows the answer may be the whole printed line (labels plus
  red values); say which parts are red in `issues` only if it matters.
- Numbering: as printed; unnumbered statements of a task get letters ("4-a", "4-b", …), parts of one numbered
  question get "-a", "-b" ("2.3-a"); rows of a matching task get "-1", "-2" ("5.1-1").
- Matching tables (assign each element to a column): one item per element, `options` = the column headers,
  `correct` = the column it belongs to (from the solution table); the solution table itself need not be copied.
- A marking note that applies to several items of a task (e.g. "0.5 points per correct answer") goes into `notes`
  of each item it applies to.
- `pages` are PDF page numbers (the `p` of the tags), one higher than the printed "Seite" numbers.
- Skip the cover page, instructions to candidates and score boxes. Nothing from other files.
- Health insurance (KV) solution PDFs are scans without text: not processed.

## Review: every item must be a question a candidate can answer from its prompt

The model sees only `context`, `question`, `options` and attachments, never `answer`/`notes`. Find and fix:

1. **Not a question.** The item's `question` is only an instruction, heading, case description or introduction
   ("Bitte beantworten Sie die folgenden Fragen", "Ausgangslage …", "Hinweis …", "Veuillez compléter les textes
   suivants :") and asks nothing, or the actual question sits elsewhere. Often this text is the context the next
   items need. Fix: merge it where it belongs: into the `context` of every following item that needs it (usually
   all items of the same task), or into the item whose question it introduces. Delete the item only if nothing
   is left; any red solution text it held goes to the item that asks for it.
2. **Material only in the answer.** The question says "complete the following text", "use the template below",
   "fill in the certificate", but that text or template is only in `answer` (or nowhere). Fix: put the exam text
   into `question` with every red part replaced by `____` (one gap per red part, in order); `answer` keeps only
   the fills, one line per gap, as "fill" or "label: fill"; kind `fill_in` (or `table` for tables).
3. **Earlier parts missing.** A follow-up refers to earlier exam text ("aus Aufgabe 7.2", "dieselbe Person",
   "la situation ci-dessus") that is not in its `context`. Fix: add that exam text (black text only) to `context`.
   If it needs the *result* of an earlier part, which the exam does not give, say so in `issues`.
4. **Doubled text** (same lines in `context` and `question`): keep it once.

Rules: never lose exam text (every line that was in some item's `context`/`question`/`options` must still be in
some item); never put red solution text into `question`/`context`/`options`; keep `task` and `number` of kept
items unchanged; copy verbatim as before. Log every change in
`benchmark/feas_items/<lang>/<year>/review.md` (subject, number, problem 1-4, what was done).
Checks: `uv run collectors/feas_items_check.py <year> <lang>` (0 schema errors; not verbatim / uncovered red no
worse than before) and `uv run collectors/feas_items_lost.py <year> <lang>` (0 lost lines; compares with git HEAD).
