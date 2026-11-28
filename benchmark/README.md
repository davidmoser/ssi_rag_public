# SSI RAG benchmark

Measures how well a system (bare model, our bot, another chatbot) answers questions on Swiss social insurance law and
practice. Runs with [Inspect](https://inspect.aisi.org.uk/) (`inspect-ai`, project dependency). The question sets
and run logs are not in the public repository; build them as in the top-level README (Reproduce).

Question sets: v0 (one test run), v1 (reviewed: every item answerable from its prompt), v2 (= v1 plus exam weights per
item), v3 (= v2 plus the German past papers 2017-2024; the task's default, in use). See `vN/CHANGES.md`.

One question set holds every exam year; `-T years=` picks them, and each item's `as_of` (the exam year) is also its
law date:
- **test set**, `years=2025` (the default): the scores we report. German: 433 items, the same as in v2.
- **development set**, `years=2017-2024`: 3,083 German items, for tuning, trials and inspecting answers.
- `years=all` for both. When a new exam series is added, it becomes the test year and 2025 joins development.
We currently run German questions only (`-T langs=de`).

## Layout

```
benchmark/
  README.md               this file
  feas_items/<lang>/<year>/  source of every version: FEAS exam items written by agents from the tagged solution text
                          (collectors/FEAS_ITEMS.md): items/<subject>.json, items.jsonl (all subjects, from
                          feas_items_check.py), index.json (subject -> PDF and tagged file in text/), check.json
                          (checker findings), review.md (review log)
  v0/, v1/, ...           frozen question sets, one folder per version
    items.jsonl           one question per line (fields below)
    CHANGES.md            how this version was built and what changed against the previous one
  build.py                builds a new version from all checked exam series: `uv run benchmark/build.py v4 v3`
                          (stable IDs, -rN for revised items)
  check_leaks.py          lists items whose prompt shows solution text (run on every new version)
  ssi_rag_eval.py          Inspect task: prompt, solver, scorers (reads a version folder); -T system=<name> runs a
                          bot system (bot/configs/<name>.yaml, see bot/README.md)
  weights.py              exam points per item (used by build.py)
  inspect_cc.py           launcher that registers the `claudecode/<model>` provider (bot/claude_code_model.py:
                          answers through Claude Code on the subscription): `uv run benchmark/inspect_cc.py eval ...`
                          ; adds `--max-connections 30` (at most 30 answers and 30 gradings at once; 60 was not faster) unless given; use 3 with an MCP server
  tag_logs.py             adds the standard tags to run logs (after every run)
  grading_sheet.py        hand-grading sheet from a run log (`make`) and comparison with the grader (`compare`)
  grading_checks/         filled-in hand-grading sheets
  report.py               results across runs -> RESULTS.md (exam-weighted %, grades per part)
  logs/                   Inspect run logs (*.eval), versioned in git
```

## Versioning rules

- A version folder is frozen once a run has used it: never edit `vN/items.jsonl`; make `vN+1` instead.
- Item IDs are stable across versions (`feas:fachausweis:<year>:<lang>:<subject>:<task>:<number>`, e.g. `feas:fachausweis:2025:de:bv:2:2.3-b`). A new version adds items or
  retires them; it never changes an item under the same ID. A corrected item gets a new ID (suffix `-r2`).
  Scores across versions are compared on the items they share.
- Each version records its law date per item (`as_of`, e.g. the exam year), because answers depend on the law in force.
- Git commit before every run, so each log points to the exact question set and code (`git` commit hash in the run
  metadata).

## Run conventions

- Every run is tagged (Inspect metadata): `benchmark_version`, `system` (e.g. `claude-sonnet-x`, `ssi-rag-bot`),
  `system_version` (model id or bot commit), `run_note`.
- Run each system 2-3 times and report the spread, so noise is not read as progress. Do not pass `--temperature`
  (rejected by the models).
- Scoring: exact match for single choice / true-false; model-graded for open questions against the official solution
  and marking notes (points as the examiners award them). Grader: Haiku 5.5 (cheap). Checked 2026-10-28 against
  hand grading of 23 answers of the Opus run (`grading_checks/`): 17 agree, 6 graded too strictly (none too
  generously), about 3-4 percentage points too low in total; accepted. The grader prompt then got credit for
  follow-on errors (a mistake is deducted once) and English reasoning; runs before 2026-10-28 used the old prompt.
  The grader gives credit for alternatives only where the solution or notes allow them, by design.
- Main figure: share of achievable points; broken down by subject and question kind; plus item-level
  differences between runs.

## Running (uses the Claude subscription: every item is one model call, open items one more grader call)

Answers and grading go through Claude Code on the Claude subscription (`claudecode/<model>`, see
`bot/claude_code_model.py`). The cost figures in the logs do not measure session use.

Filters (`-T`, comma-separated): `years` (2025 = default, ranges like 2017-2024, `all`), `subjects` (ahv, iv, el, eo_fz, bv, uv, alv, mv, koordination, recht,
soziale_sicherheit), `langs` (de, fr, it), `papers` (whole papers added to the selection, year:subject such as 2023:bv), `kinds` (open,
table, single_choice, true_false, matching), `include_flagged` (true/false), `version` (v0), `grader` (model).

```
git commit -am "..."            # first: each run records the commit
uv run benchmark/inspect_cc.py eval benchmark/ssi_rag_eval.py --model claudecode/haiku --log-dir benchmark/logs \
    --metadata system=<name> --metadata system_version=<model id or bot commit> \
    -T subjects=bv -T langs=de --limit 20          # a small trial first
```
Bot systems (since 2026-10-31): `-T system=<name>` answers with `bot/configs/<name>.yaml` (model, prompt, steps);
pass the config's model as `--model` too (checked). The log gets the tag `system:<name>`, the config text and sha256
(`bot_system` in the run metadata) and each sample the bot's trace (`bot_trace`). Example, the German EL items:
```
uv run benchmark/inspect_cc.py eval benchmark/ssi_rag_eval.py --model claudecode/haiku -T system=haiku-el-z3 \
    -T subjects=el -T langs=de --log-dir benchmark/logs
```
The Opus runs used a 100-item sample of all languages (`--limit 100 --sample-shuffle 42`). Without `-T system` the bare
`--model` answers with the exam prompt (as all runs before 2026-10-31).

The grader defaults to `claudecode/claude-haiku-5-5` (Haiku 5.5 via the subscription; runs before 2026-10-30 graded
with the same model via the API, `anthropic/claude-haiku-5-5`); keep it the same across runs that are compared
(`-T grader=...`).

Tools on the subscription route: one remote MCP server with `-M mcp=<url>` (e.g. `-M mcp=https://mcp.opencaselaw.ch`,
Swiss case law, statutes, Botschaften, federal practice documents, commentaries); every tool call is recorded in the
sample's output metadata (`tool_calls`). Without `-M mcp` the model has no tools. Web search: the system `haiku-web`
(Claude Code's own WebSearch and WebFetch, fetch blocked for the exam sites). The old `-T web=true` works only with
`anthropic/<model>`, the API route of the runs of 2026-10-22, which we no longer use.

## Metrics (shown when you open a run; `score` is the column in the run list)

- `score`: share of exam points, each question weighted by the points it is worth in the exam; `score_stderr`.
- `score <subject>`, `score <kind>`: the same per subject and question type. Subjects carry
  the exam's paper numbers, zero-padded so the viewer sorts them in exam order: `01 AHV`, `02 IV`, `03 UV`, `05 BV`,
  `06 Soziale Sicherheit`, `07 ALV`, `08a EO/FZ`, `08b MV`, `09a Recht`, `09b Koordination`, `10 EL`.
- `grade <subject>`: exam grade per subject over all languages (share of the subject's points in all languages).
- `grade overall`: mean over the exam parts (grading scale: 60% of a paper's points = 4, half grades; parts with
  two papers = their mean), all languages together. Computed from the questions in the run, so a 100-question
  sample gives noisy grades. Scores and grades per language were dropped on 2026-11-02 (all logs recomputed). Health insurance (part 4) and the
  oral positions of parts 6 and 10 are not in the benchmark.
- Runs scored before these metrics existed were recomputed once from their stored question scores; their original
  metrics are kept in the log metadata.

## Looking at results

- One run, item by item: `uv run inspect view --log-dir benchmark/logs`
- Tags in the viewer's run list: version, `years:<…>`, `web`/`no-web`, `grader:<model>` (set by the task) and the scope
  `full`/`sample-<n>`/`subset`: run `uv run benchmark/tag_logs.py` after every run (adds missing tags, recorded in the log).
- Across runs: `uv run benchmark/report.py` writes `benchmark/RESULTS.md` (exam-weighted %, unweighted %, exam
  grades per part for runs covering whole papers, and the bot systems with their paired difference against
  `opus-memory`; no model calls). Run it after every run.
