"""Results across all runs: exam-weighted score and exam grades per part, from the Inspect logs.

For every log in benchmark/logs, the per-item scores are combined with the exam weights of the newest benchmark
version (matched by item ID; IDs revised in later versions are matched by their base ID). No model is called.

- exam-weighted %: share of exam points (headline); unweighted %: average per item (as reported before v2)
- grades (only where a run covers a whole subject in all its languages): grade per subject from the grading scale
  (BP-2026_Notenschluessel.pdf: 60% -> 4, half grades), all languages together; grade per exam part (mean of its
  subjects, one decimal, as in the exam regulations Ziff. 6.22), overall grade (mean of the parts, one decimal).
  Grades per language were dropped on 2026-11-02 (user). Health insurance
  (part 4) and the oral positions of parts 6 and 10 are not in the benchmark.
- systems (progression): one row per bot system (tag `system:<name>`, bot/configs), its runs averaged, and the
  paired difference against the baseline system on the items both answered (per item: mean over each system's
  runs; exam-weighted; ± standard error). Only runs graded with the current grader prompt (since GRADER_PROMPT_SINCE)
  and the same grader as the baseline.

Usage: uv run benchmark/report.py        # writes benchmark/RESULTS.md
"""
import json
import re
from collections import defaultdict
from pathlib import Path

from inspect_ai.log import read_eval_log

HERE = Path(__file__).resolve().parent
SCALE = [(92, 6), (84, 5.5), (76, 5), (68, 4.5), (60, 4), (50, 3.5), (40, 3), (30, 2.5), (20, 2), (10, 1.5), (0, 1)]
PARTS = [("1 AHV", ["ahv"]), ("2 IV", ["iv"]), ("3 UV", ["uv"]), ("5 BV", ["bv"]),
         ("6 Soz. Sicherheit*", ["soziale_sicherheit"]), ("7 ALV", ["alv"]), ("8 EO/FZ + MV", ["eo_fz", "mv"]),
         ("9 Recht + Koord.", ["recht", "koordination"]), ("10 EL*", ["el"])]
base = lambda item_id: re.sub(r"-r\d+$", "", item_id)
BASELINE = "opus-memory"
GRADER_PROMPT_SINCE = "2026-10-28"  # grader prompt with follow-on errors and English reasoning (benchmark/README.md)


def grade(pct: float) -> float:
    return next(g for threshold, g in SCALE if pct >= threshold)


def one_decimal(x: float) -> float:
    return float(f"{x + 1e-9:.1f}")


def newest_items() -> dict:
    versions = sorted((p for p in HERE.glob("v*/items.jsonl")), key=lambda p: int(p.parent.name[1:]))
    items = {}
    for line in open(versions[-1]):
        it = json.loads(line)
        items[base(it["id"])] = it
    return items


def paired(sys_items: dict, base_items: dict) -> tuple[float, float, int, int, int]:
    """Exam-weighted mean difference (points of 100) on shared items, its standard error, items, better, worse."""
    shared = sorted(set(sys_items) & set(base_items))
    ws = [sys_items[i][1] for i in shared]
    ds = [sys_items[i][0] - base_items[i][0] for i in shared]
    n, total = len(shared), sum(ws)
    if not n:
        return float("nan"), float("nan"), 0, 0, 0
    mean = sum(w * d for w, d in zip(ws, ds)) / total
    se = (n / (n - 1) * sum((w * (d - mean)) ** 2 for w, d in zip(ws, ds))) ** 0.5 / total if n > 1 else 0.0
    return 100 * mean, 100 * se, n, sum(d > 1e-9 for d in ds), sum(d < -1e-9 for d in ds)


def systems_table(by_system: dict) -> list[str]:
    """by_system: name -> list of (created, grader, weighted %, {item: (score, weight)})."""
    graders = {r[1] for r in by_system.get(BASELINE, [])}
    if not graders:
        return []
    grader = sorted(graders)[0]
    out = [f"## Systems (progression)", "",
           f"Bot systems (`bot/configs/<name>.yaml`), test-set runs (2025) graded by {grader} since {GRADER_PROMPT_SINCE}. Paired",
           f"difference against {BASELINE} on the items both answered (per item the mean over each system's runs),",
           "exam-weighted, ± standard error; better/worse = items that scored higher/lower.", "",
           f"| System | Runs | Items | Exam-weighted % (mean of runs) | vs {BASELINE} | Better / worse items |",
           "|---|---|---|---|---|---|"]
    def item_means(runs):
        acc = defaultdict(list)
        for r in runs:
            for i, v in r[3].items():
                acc[i].append(v)
        return {i: (sum(x[0] for x in vs) / len(vs), vs[0][1]) for i, vs in acc.items()}
    base_items = item_means([r for r in by_system[BASELINE] if r[1] == grader])
    for name, runs in sorted(by_system.items(), key=lambda kv: (kv[0] != BASELINE, min(r[0] for r in kv[1]))):
        runs = [r for r in runs if r[1] == grader]
        if not runs:
            continue
        items = item_means(runs)
        mean = sum(r[2] for r in runs) / len(runs)
        if name == BASELINE:
            out.append(f"| {name} | {len(runs)} | {len(items)} | **{mean:.1f}** | – | – |")
            continue
        d, se, n, better, worse = paired(items, base_items)
        out.append(f"| {name} | {len(runs)} | {len(items)} | **{mean:.1f}** | {d:+.1f} ± {se:.1f} ({n} items) "
                   f"| {better} / {worse} |")
    return out + [""]


def main():
    items = newest_items()
    paper_size = defaultdict(int)  # (exam year, subject) -> items in all languages
    for it in items.values():
        paper_size[(str(it["as_of"]), it["subject"])] += 1
    runs, grade_tables = [], []
    by_system = defaultdict(list)
    for path in sorted(HERE.glob("logs/*.eval")):
        log = read_eval_log(str(path))
        if log.status != "success" or not log.samples:
            continue  # unfinished or cancelled run
        num = den = 0.0
        plain = []
        item_scores = {}
        papers = defaultdict(lambda: [0.0, 0.0, 0])  # (exam year, subject) -> [score x weight, weight, items]
        for s in log.samples:
            it = items[base(str(s.id))]
            v = list(s.scores.values())[0].as_float()
            w = it["weight"]
            num, den = num + v * w, den + w
            plain.append(v)
            item_scores[base(str(s.id))] = (v, w)
            p = papers[(str(it["as_of"]), it["subject"])]
            p[0] += v * w; p[1] += w; p[2] += 1
        tags = sorted(t for t in (log.tags or []) if not t.startswith("grader:"))
        grader = next((t[7:] for t in log.tags or [] if t.startswith("grader:")), "?")
        years = sorted({y for y, _ in papers})
        span = years[0] if len(years) == 1 else f"{years[0]}-{years[-1]}"
        runs.append((log.eval.created[:16].replace("T", " "), log.eval.model.split("/")[-1], ", ".join(tags), grader,
                     len(log.samples), 100 * num / den, 100 * sum(plain) / len(plain), path.name, span))
        system = next((t[7:] for t in log.tags or [] if t.startswith("system:")), None)
        if system and log.eval.created[:10] >= GRADER_PROMPT_SINCE and span == "2025":  # test set only
            by_system[system].append((log.eval.created, grader, 100 * num / den, item_scores))
        full = {k for k, p in papers.items() if p[2] == paper_size[k]}
        for year in sorted({y for y, _ in full}):  # one grade table per exam year with a whole paper
            rows = []
            for name, subjects in PARTS:
                if not all((year, sub) in full for sub in subjects):
                    rows.append((name, "–")); continue
                pcts = [100 * papers[(year, sub)][0] / papers[(year, sub)][1] for sub in subjects]
                rows.append((name, (one_decimal(sum(grade(p) for p in pcts) / len(pcts)), pcts)))
            g = [c[0] for _, c in rows if c != "–"]
            overall = one_decimal(sum(g) / len(g)) if len(g) == len(PARTS) else "–"
            grade_tables.append((runs[-1], rows, overall, year))

    out = ["# Benchmark results", "",
           "Generated by `uv run benchmark/report.py` from the logs in `benchmark/logs` (no model calls). Weights from",
           "the newest benchmark version. **Exam-weighted %** = share of exam points (headline); unweighted % = average",
           "per item. All runs so far graded by the grader shown, not yet validated.", "",
           "Exam years: 2025 = test set, 2017-2024 = development set (never mixed in one figure unless a run did).", "",
           "| Run (UTC) | Model | Tags | Grader | Years | Items | Exam-weighted % | Unweighted % |",
           "|---|---|---|---|---|---|---|---|"]
    for created, model, tags, grader, n, weighted, unweighted, _, span in runs:
        out.append(f"| {created} | {model} | {tags} | {grader} | {span} | {n} | **{weighted:.1f}** | {unweighted:.1f} |")
    out += ["", "Runs on a 100-item sample are noisy: in two Haiku runs on the same items, 12 of 88 unchanged items scored",
            "half a point or more differently.", ""] + systems_table(by_system) + [
            "## Exam grades (runs covering whole exam papers)", "",
            "Grade per part from the grading scale (60% of a paper's points = 4, half grades; a part with two papers is",
            "their mean). Overall = mean of the 9 parts in the benchmark. Not included: part 4 health insurance (scans),",
            "oral positions of parts 6 and 10 (* = written position only).", ""]
    for run, rows, overall, year in grade_tables:
        out.append(f"### Exam {year}: {run[0]} – {run[1]} ({run[2]}), graded by {run[3]}")
        out.append("")
        out.append("| Part | Grade (score) |")
        out.append("|---|---|")
        for name, c in rows:
            out.append(f"| {name} | " + ("–" if c == "–" else f"{c[0]:.1f} ({' / '.join(f'{p:.0f}%' for p in c[1])})") + " |")
        out.append(f"| **Overall** | **{overall}** |")
        out.append("")
    (HERE / "RESULTS.md").write_text("\n".join(out) + "\n")
    print("\n".join(out))


if __name__ == "__main__":
    main()
