"""Phase 6 steps 4-6: the diagnosis variants against the haiku-dense-rag baseline, on the same development items.

Variants (bot/configs): haiku-dense-gold (step 4, articles cited in the official solution put among the passages),
haiku-dense-only (step 5, answer from the passages alone), opus-dense-rag (step 6, Opus with the same passages).
Runs are found by their system tag (task arg `system`) among the logs of the phase 6 item selection
(-T years=2024 -T langs=de -T papers=2023:bv); only finished logs count. Baseline: the two haiku-dense-rag runs
of step 2 (lost_points.RUNS).

Per item the score is the mean over a system's runs; differences are paired, exam-weighted, ± standard error.
The baseline's lost points are split by the step 3 cause of each item-run (lost_points/causes.jsonl, hand checks
win), and a variant's change per item is split the same way, so the table says which causes a variant repairs.
No model calls. Usage: uv run benchmark/analysis/phase6.py   # -> phase6/results.md
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

from inspect_ai.log import read_eval_log, read_eval_log_samples

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from law_search import gold  # noqa: E402
from lost_points import CAUSE_NAMES, CAUSES, HAND, LOGS, RUNS  # noqa: E402

OUT = Path(__file__).resolve().parent / "phase6"
VARIANTS = {"haiku-dense-gold": "step 4: perfect retrieval", "haiku-dense-only": "step 5: context only",
            "opus-dense-rag": "step 6: Opus 5.5", "opus-dense-only": "Opus 5.5, context only"}
SELECTION = {"years": "2024", "langs": "de", "papers": "2023:bv"}
NOT_FOUND = "nicht in den quellen gefunden"


def _score(s) -> float:
    v = list(s.scores.values())[0].value
    return float(v if isinstance(v, (int, float)) else v.get("score"))


def find_runs() -> dict[str, list[Path]]:
    runs = defaultdict(list)
    for path in sorted(LOGS.glob("2026-11-2*.eval")):
        try:
            log = read_eval_log(str(path), header_only=True)
        except Exception:  # a log still being written
            continue
        args = {k: str(v) for k, v in (log.eval.task_args or {}).items()}
        if log.status == "success" and args.get("system") in VARIANTS \
                and all(args.get(k) == v for k, v in SELECTION.items()):
            runs[args["system"]].append(path)
    return runs


def load(path: Path) -> dict:
    return {s.id: s for s in read_eval_log_samples(str(path)) if not s.error and s.scores}


def causes() -> dict[str, str]:
    out = {}
    for f in (CAUSES, HAND):  # hand checks override
        for line in open(f):
            r = json.loads(line)
            if r.get("cause") in CAUSE_NAMES:
                out[r["key"]] = r["cause"]
    return out


def paired(a: dict, b: dict, w: dict, ids) -> tuple[float, float, int, int]:
    ids = [i for i in ids if i in a and i in b]
    tw = sum(w[i] for i in ids)
    if not ids or not tw:
        return float("nan"), float("nan"), 0, 0
    ds = [a[i] - b[i] for i in ids]
    mean = sum(w[i] * d for i, d in zip(ids, ds)) / tw
    n = len(ids)
    se = (n / (n - 1) * sum((w[i] * (d - mean)) ** 2 for i, d in zip(ids, ds))) ** 0.5 / tw if n > 1 else 0.0
    return 100 * mean, 100 * se, sum(d > 1e-9 for d in ds), sum(d < -1e-9 for d in ds)


def wmean(s: dict, w: dict, ids) -> float:
    ids = [i for i in ids if i in s]
    return 100 * sum(w[i] * s[i] for i in ids) / sum(w[i] for i in ids) if ids else float("nan")


def main():
    base_runs = [load(LOGS / p) for p in RUNS.values()]
    ids = sorted(set.intersection(*(set(r) for r in base_runs)))
    meta = {i: base_runs[0][i].metadata for i in ids}
    w = {i: float(meta[i]["weight"]) for i in ids}
    base = {i: sum(_score(r[i]) for r in base_runs) / len(base_runs) for i in ids}
    cz = causes()
    # the baseline's lost points per item split by cause (share of each cause among its lost item-runs)
    share = {}
    for i in ids:
        lost = {name: 1 - _score(r[i]) for name, r in zip(RUNS, base_runs)}
        tot = sum(lost.values())
        share[i] = defaultdict(float)
        if tot <= 1e-9:
            share[i]["full in baseline"] = 1.0
            continue
        for name, x in lost.items():
            if x > 1e-9:
                share[i][cz.get(f"{i}|{name}", "unclassified")] += x / tot
    has_gold = {i for i in ids if gold(meta[i].get("answer") or "")}

    found = find_runs()
    systems, answers = {}, {}
    for sysname in VARIANTS:
        runs = [load(p) for p in found.get(sysname, [])]
        if not runs:
            continue
        common = [i for i in ids if all(i in r for r in runs)]
        systems[sysname] = ({i: sum(_score(r[i]) for r in runs) / len(runs) for i in common}, len(runs), found[sysname])
        answers[sysname] = {i: [r[i].output.completion for r in runs] for i in common}

    total_w = sum(w.values())
    out = ["# Phase 6 steps 4-6: diagnosis variants against haiku-dense-rag", "",
           "Generated by `benchmark/analysis/phase6.py` (no model calls). Development items: German 2024 plus the "
           "2023 BV paper (`-T years=2024 -T langs=de -T papers=2023:bv`). Baseline: haiku-dense-rag, mean of 2 runs "
           "(step 2). Exam-weighted points of 100; differences paired per item, ± standard error; better / worse = "
           "items that score higher / lower than the baseline mean.", "",
           "| System | Runs | Items | Score | Baseline on these items | Difference | Better / worse |",
           "|---|---|---|---|---|---|---|",
           f"| haiku-dense-rag (baseline) | {len(base_runs)} | {len(ids)} | {wmean(base, w, ids):.1f} | | | |"]
    for sysname, (sc, n, _) in systems.items():
        d, se, better, worse = paired(sc, base, w, ids)
        out.append(f"| {sysname} ({VARIANTS[sysname]}) | {n} | {len(sc)} | **{wmean(sc, w, ids):.1f}** | "
                   f"{wmean(base, w, list(sc)):.1f} | {d:+.1f} ± {se:.1f} | {better} / {worse} |")
    out += ["", "Logs: " + "; ".join(f"{s}: " + ", ".join(p.name for p in v[2]) for s, v in systems.items()), ""]

    # lost points by step 3 cause, and what each variant changes there (points of 100 over all items)
    groups = CAUSE_NAMES + ["unclassified", "full in baseline"]
    out += ["## Change by the cause of the baseline's lost points", "",
            "Points of 100 (all items' weight). An item's change is split over the causes of its lost baseline "
            "item-runs, like its lost points. A negative change in \"full in baseline\" is a new loss.", "",
            "| Cause (step 3) | Items | Lost in baseline | " + " | ".join(systems) + " |",
            "|---|---|---|" + "---|" * len(systems)]
    for g in groups:
        gi = [i for i in ids if share[i].get(g)]
        if not gi:
            continue
        lost = 100 * sum(w[i] * (1 - base[i]) * share[i][g] for i in gi) / total_w
        cells = []
        for sc, _, _ in systems.values():
            ch = 100 * sum(w[i] * (sc[i] - base[i]) * share[i][g] for i in gi if i in sc) / total_w
            cells.append(f"{ch:+.1f}")
        out.append(f"| {g} | {len(gi)} | {lost:.1f} | " + " | ".join(cells) + " |")

    # step 4: items whose solution cites an article with its act
    out += ["", "## Items whose official solution cites an article with its act", "",
            "Only these items get different passages in step 4; the others are a third run of the baseline prompt.", "",
            "| Items | n | Baseline | " + " | ".join(systems) + " |", "|---|---|---|" + "---|" * len(systems)]
    for label, sel in [("solution cites an article", [i for i in ids if i in has_gold]),
                       ("solution cites none", [i for i in ids if i not in has_gold])]:
        cells = []
        for sc, _, _ in systems.values():
            d, se, b, wo = paired(sc, base, w, sel)
            cells.append(f"{wmean(sc, w, sel):.1f} ({d:+.1f} ± {se:.1f})")
        out.append(f"| {label} | {len(sel)} | {wmean(base, w, sel):.1f} | " + " | ".join(cells) + " |")

    # by subject and kind
    for key, title in [("subject", "By subject"), ("kind", "By kind")]:
        out += ["", f"## {title}", "", f"| {key} | n | Baseline | " + " | ".join(systems) + " |",
                "|---|---|---|" + "---|" * len(systems)]
        vals = sorted({meta[i][key] for i in ids})
        for v in vals:
            sel = [i for i in ids if meta[i][key] == v]
            cells = [f"{wmean(sc, w, sel):.1f} ({paired(sc, base, w, sel)[0]:+.1f})" for sc, _, _ in systems.values()]
            out.append(f"| {v} | {len(sel)} | {wmean(base, w, sel):.1f} | " + " | ".join(cells) + " |")

    for only in ("haiku-dense-only", "opus-dense-only"):
        if only not in answers:
            continue
        sc = systems[only][0]
        nf = [i for i, a in answers[only].items() if any(NOT_FOUND in x.lower() for x in a)]
        out += ["", f"## {only}: answers that say a point is not in the sources", "",
                f"{len(nf)} of {len(sc)} items have an answer containing \"nicht in den Quellen gefunden\"; on these the "
                f"baseline scores {wmean(base, w, nf):.1f}, {only} {wmean(sc, w, nf):.1f} "
                f"({paired(sc, base, w, nf)[0]:+.1f} ± {paired(sc, base, w, nf)[1]:.1f}). On the other items: baseline "
                f"{wmean(base, w, [i for i in sc if i not in nf]):.1f}, {only} "
                f"{wmean(sc, w, [i for i in sc if i not in nf]):.1f}."]

    OUT.mkdir(exist_ok=True)
    (OUT / "results.md").write_text("\n".join(out) + "\n")
    print("\n".join(out))


if __name__ == "__main__":
    main()
