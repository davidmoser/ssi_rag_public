"""Figures and figure data for the README write-up. No model calls.

Test set: the 433 German items of 2025 (benchmark v3 weights), share of exam points, per item the mean over a
system's runs. Noise: standard error of the exam-weighted mean over items (a run's own spread is about the same size).
Cost: API-equivalent dollars per 100 questions from the token counts in the logs (the answering model and any
model call in the bot's steps; the grader and Nebius embeddings left out, web search fees left out), at the list
prices below. Development diagnosis: phase 6 items (German 2024 plus the 2023 BV paper), via phase6.py.

Usage: uv run benchmark/analysis/writeup.py   # -> results/*.png, results/figures.md
"""
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from inspect_ai.log import read_eval_log_samples  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "benchmark"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from report import base, newest_items  # noqa: E402

LOGS = ROOT / "benchmark" / "logs"
OUT = ROOT / "results"
PRICE = {"opus": (4.0, 20.0), "haiku": (0.10, 0.50)}  # $ per 1M input / output tokens; cache write 1.25x, read 0.1x
GRADER = ("claudecode/claude-haiku-5-5", "anthropic/claude-haiku-5-5")

# system -> (model, setup, log name prefixes, recall@20 of its search on the development recall set)
# Recall: benchmark/analysis/{law,graph,concept,dense,rerank}_search results (502 cited Fedlex articles).
SYSTEMS = {
    "haiku-memory": ("Haiku", "from memory", ["2026-11-02T15-11-37"], None),
    "haiku-web": ("Haiku", "web search", ["2026-11-02T16-19-37"], None),
    "haiku-graph-struct": ("Haiku", "structure graph", ["2026-11-12T22-04-09", "2026-11-12T22-26-34"], 63.9),
    "haiku-law-rag": ("Haiku", "BM25 RAG", ["2026-11-10T22-09-20", "2026-11-11T07-57-54"], 73.3),
    "haiku-graph-concept": ("Haiku", "concept graph", ["2026-11-18T15-06-27", "2026-11-18T15-07-39"], 80.9),
    "haiku-dense-rag": ("Haiku", "dense RAG", ["2026-11-18T23-35-41", "2026-11-18T23-46-00"], 83.7),
    "haiku-hybrid-rag": ("Haiku", "hybrid RAG", ["2026-11-18T23-55-36", "2026-11-19T00-10-53"], 85.9),
    "haiku-hybrid-rerank": ("Haiku", "hybrid + rerank", ["2026-11-19T13-14-23", "2026-11-19T13-33-38"], 90.2),
    "opus-memory": ("Opus", "from memory", ["2026-11-25T11-08-08"], None),
    "opus-web": ("Opus", "web search", ["2026-11-26T00-53-48"], None),  # finished with eval-retry: last log has all
    "opus-dense-rag": ("Opus", "dense RAG", ["2026-11-25T19-57-13"], 83.7),
}
# phase 6 lost points by cause (lost_points.py: Haiku classifier, hand checks win), in this order
CAUSES = [("answer", "rule in passages, misapplied"), ("search", "rule not in passages, model didn't know it"),
          ("grader", "grader or solution wrong"), ("bug", "benchmark bug (split-question points)"),
          ("material", "missing material (exam annex tables, 2024 politics)"), ("figure", "right method, wrong figure")]

# reference palette (dataviz skill, light mode)
INK, INK2, GRID, SURFACE = "#0b0b0b", "#52514e", "#e4e3df", "#ffffff"
COLOR = {"Haiku": "#2a78d6", "Opus": "#eb6834"}
SERIES = ["#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]  # causes: not the model colours


def cost(model: str, u) -> float:
    i, o = PRICE["opus" if "opus" in model else "haiku"]
    return (u.input_tokens * i + u.output_tokens * o + (u.input_tokens_cache_write or 0) * 1.25 * i
            + (u.input_tokens_cache_read or 0) * 0.1 * i) / 1e6


def test_systems() -> dict:
    items = {i: it for i, it in newest_items().items() if ":2025:de:" in i}
    out = {}
    for name, (model, setup, prefixes, recall) in SYSTEMS.items():
        scores, dollars = defaultdict(list), []
        for pre in prefixes:
            path = next(LOGS.glob(pre + "*.eval"))
            run_cost, run_n = 0.0, 0
            for s in read_eval_log_samples(str(path), all_samples_required=False):
                b = base(str(s.id))
                if b not in items or s.error or not s.scores:
                    continue
                v = list(s.scores.values())[0].value
                scores[b].append(float(v if isinstance(v, (int, float)) else v["score"]))
                run_n += 1
                run_cost += sum(cost(m, u) for m, u in (s.model_usage or {}).items() if m not in GRADER)
            dollars.append(100 * run_cost / run_n)
        assert len(scores) == len(items), (name, len(scores))
        w = {i: float(items[i]["weight"]) for i in scores}
        tw = sum(w.values())
        x = {i: sum(v) / len(v) for i, v in scores.items()}
        mean = sum(w[i] * x[i] for i in x) / tw
        n = len(x)
        se = (n / (n - 1) * sum((w[i] * (x[i] - mean)) ** 2 for i in x)) ** 0.5 / tw
        out[name] = dict(model=model, setup=setup, runs=len(prefixes), score=100 * mean, se=100 * se,
                         cost=sum(dollars) / len(dollars), recall=recall)
    return out


def dev_diagnosis() -> dict:
    from lost_points import LOGS as PLOGS, RUNS
    from phase6 import _score, find_runs, load, wmean
    base_runs = [load(PLOGS / p) for p in RUNS.values()]
    ids = sorted(set.intersection(*(set(r) for r in base_runs)))
    w = {i: float(base_runs[0][i].metadata["weight"]) for i in ids}
    mean = lambda runs: {i: sum(_score(r[i]) for r in runs) / len(runs) for i in ids if all(i in r for r in runs)}
    found = find_runs()
    res = {"haiku-dense-rag": wmean(mean(base_runs), w, ids)}
    for name in ("haiku-dense-only", "opus-dense-rag", "opus-dense-only", "haiku-dense-gold"):
        res[name] = wmean(mean([load(p) for p in found[name]]), w, ids)
    res["items"] = len(ids)
    return res


def style(ax, grid_axis="x"):
    ax.set_facecolor(SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(INK2)
    ax.tick_params(colors=INK2, labelcolor=INK)
    ax.grid(axis=grid_axis, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def fig_recall(t: dict):
    rag = [k for k in t if t[k]["model"] == "Haiku" and t[k]["recall"]]
    fig, ax = plt.subplots(figsize=(6.5, 4.2), facecolor=SURFACE)
    style(ax, "both")
    for k in rag:
        r = t[k]
        ax.errorbar(r["recall"], r["score"], yerr=r["se"], fmt="o", ms=7, color=COLOR["Haiku"], ecolor=GRID,
                    elinewidth=1.5, mec=SURFACE, mew=1.5)
        left = k in ("haiku-hybrid-rerank", "haiku-hybrid-rag")
        dy = -14 if k == "haiku-graph-concept" else -4
        ax.annotate(r["setup"], (r["recall"], r["score"]), xytext=(-8 if left else 8, dy), textcoords="offset points",
                    fontsize=9, color=INK, ha="right" if left else "left")
    ax.set_xlabel("Recall@20: cited articles found %", color=INK)
    ax.set_ylabel("Test score %", color=INK)
    ax.set_xlim(60, 93)
    ax.set_ylim(78, 90)
    ax.set_title("Recall rises by 26 points, the score by 5", color=INK, loc="left", fontsize=11)
    fig.tight_layout()
    fig.savefig(OUT / "recall_vs_score.png", dpi=150)


def fig_cost(t: dict):
    fig, ax = plt.subplots(figsize=(7, 4.4), facecolor=SURFACE)
    style(ax, "both")
    pts = sorted(t.values(), key=lambda r: r["cost"])
    frontier, best = [], -1
    for r in pts:
        if r["score"] > best:
            frontier.append(r)
            best = r["score"]
    fx, fy = [], []
    for a, b in zip(frontier, frontier[1:] + [None]):
        fx.append(a["cost"]); fy.append(a["score"])
        if b:
            fx.append(b["cost"]); fy.append(a["score"])
    ax.plot(fx, fy, color=INK2, lw=1, ls="--", zorder=1, label="Pareto frontier")
    for model in ("Haiku", "Opus"):
        rs = [r for r in pts if r["model"] == model]
        ax.scatter([r["cost"] for r in rs], [r["score"] for r in rs], s=55, color=COLOR[model], edgecolor=SURFACE,
                   linewidth=1.5, zorder=3, label=model)
    # label offsets in points (x, y, horizontal alignment), placed by hand
    place = {"haiku-memory": (6, 4, "left"), "haiku-web": (6, 4, "left"), "haiku-graph-concept": (-7, -6, "right"),
             "haiku-dense-rag": (-7, 1, "right"), "haiku-hybrid-rag": (0, 7, "center"),
             "haiku-graph-struct": (7, -4, "left"), "haiku-law-rag": (7, -4, "left"),
             "haiku-hybrid-rerank": (4, 6, "left"), "opus-memory": (7, -9, "left"), "opus-web": (-7, 4, "right"),
             "opus-dense-rag": (-7, 0, "right")}
    for k, r in t.items():
        dx, dy, ha = place[k]
        ax.annotate(r["setup"].replace(" RAG", ""), (r["cost"], r["score"]), xytext=(dx, dy),
                    textcoords="offset points", fontsize=8.5, color=INK, ha=ha)
    ax.set_xscale("log")
    ax.set_xticks([0.2, 0.5, 1, 2, 5, 10], ["$0.20", "$0.50", "$1", "$2", "$5", "$10"])
    ax.set_xlabel("Price per 100 questions", color=INK)
    ax.set_ylabel("Test score %", color=INK)
    ax.set_ylim(60, 96)
    ax.legend(frameon=False, fontsize=9, loc="lower right")
    ax.set_title("Cost vs. score", color=INK, loc="left", fontsize=11)
    fig.tight_layout()
    fig.savefig(OUT / "cost_vs_score.png", dpi=150)


def fig_diagnosis():
    from lost_points import lost_by_cause
    lost = lost_by_cause()
    assert not set(lost["haiku"]) - {c for c, _ in CAUSES}, lost["haiku"]
    fig, a2 = plt.subplots(figsize=(7.5, 3.4), facecolor=SURFACE)
    style(a2, "x")
    left = [0.0, 0.0]
    for (cause, label), c in zip(CAUSES, SERIES):
        h, o = lost["haiku"].get(cause, 0.0), lost["opus"].get(cause, 0.0)
        a2.barh([1, 0], [h, o], left=left, height=0.55, color=c, edgecolor=SURFACE, linewidth=2, label=label)
        left = [left[0] + h, left[1] + o]
    for y, tot in zip([1, 0], left):
        a2.text(tot + 0.3, y, f"{tot:.1f}", va="center", fontsize=9, color=INK)
    a2.set_yticks([1, 0], ["Haiku", "Opus"])
    a2.set_xlim(0, 20)
    a2.set_xlabel("Exam points lost out of 100", color=INK)
    a2.legend(frameon=False, fontsize=8, loc="upper center", bbox_to_anchor=(0.5, -0.25), ncol=2)
    fig.tight_layout()
    fig.savefig(OUT / "diagnosis.png", dpi=150, bbox_inches="tight")


def main():
    OUT.mkdir(exist_ok=True)
    t = test_systems()
    d = dev_diagnosis()
    lines = ["# Figure data (generated by `benchmark/analysis/writeup.py`)", "",
             "| System | Model | Setup | Runs | Test score | ± | Recall@20 | $ per 100 questions |",
             "|---|---|---|---|---|---|---|---|"]
    for k, r in t.items():
        lines.append(f"| {k} | {r['model']} | {r['setup']} | {r['runs']} | {r['score']:.1f} | {r['se']:.1f} | "
                     f"{r['recall'] or ''} | {r['cost']:.2f} |")
    lines += ["", f"Development diagnosis ({d.pop('items')} items): "
              + ", ".join(f"{k} {v:.1f}" for k, v in d.items())]
    (OUT / "figures.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    fig_recall(t)
    fig_cost(t)
    fig_diagnosis()


if __name__ == "__main__":
    main()
