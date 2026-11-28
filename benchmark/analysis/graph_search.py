"""Measure the structure-graph search alone (phase 4 step 1) on the recall set of law_search.py: are the articles
cited in the official solution among the Fedlex passages the graph picks? Development items only, no answer model.

One graph plan per item (bot/sources/graph.plan, Haiku, low effort), cached in graph_search/plans.jsonl, so all
variants run on the same plans. Variants:
  named / labels / entry   the seeds alone (named articles, label hits, both)
  graph@k                  PageRank from the seeds, the k best Fedlex articles (default parameters)
  grid                     parameter variants at k = 20 (alpha, rev, hub, w_label)
Reach: for gold articles the default graph@20 misses, the distance from the seeds over the year's edges
(1 or 2 hops, further or not connected): the ceiling of a citation graph with these seeds.

Usage:
  uv run benchmark/analysis/graph_search.py plans [--limit N] [--workers 32]
  uv run benchmark/analysis/graph_search.py measure        # -> graph_search/results.md, items.jsonl
"""
import asyncio
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from law_search import dev_items, found  # noqa: E402

from bot.sources import graph, law_query  # noqa: E402
from bot.sources.law import index as law_index  # noqa: E402

OUT = Path(__file__).resolve().parent / "graph_search"
PLANS = OUT / "plans.jsonl"
MODEL = "claudecode/haiku"
DEFAULT = {"alpha": 0.5, "rev": 1.0, "hub": 0.0, "w_label": 0.5, "w_next": 0.0, "k_labels": 10}
GRID = [{**DEFAULT, **x} for x in (
    {"alpha": 0.3}, {"alpha": 0.7}, {"alpha": 0.85}, {"rev": 0.5}, {"rev": 2.0}, {"hub": 0.3}, {"hub": 0.6},
    {"w_label": 0.25}, {"w_label": 1.0}, {"w_label": 0.0}, {"w_next": 0.5}, {"w_next": 1.0}, {"w_next": 2.0},
    {"w_next": 1.0, "alpha": 0.7}, {"w_next": 1.0, "hub": 0.3},
    {"w_next": 1.0, "alpha": 0.7, "k_labels": 5}, {"w_next": 1.0, "alpha": 0.7, "k_labels": 3},
    {"w_next": 1.0, "alpha": 0.85, "k_labels": 5}, {"w_next": 1.0, "alpha": 0.7, "k_labels": 5, "w_label": 0.25})]


def load_plans() -> dict:
    return {json.loads(line)["id"]: json.loads(line) for line in open(PLANS)} if PLANS.exists() else {}


async def make_plans(limit: int | None, workers: int):
    from inspect_ai.model import get_model
    from bot import claude_code_model  # noqa: F401
    model = get_model(MODEL, effort="low")
    sha = hashlib.sha256(graph.PLAN_PROMPT.encode()).hexdigest()[:12]
    have = load_plans()
    todo = [i for i in dev_items() if i["id"] not in have][:limit]
    print(f"{len(todo)} items to plan ({len(have)} cached), {workers} at a time", flush=True)
    sem, done, errors = asyncio.Semaphore(workers), 0, 0
    OUT.mkdir(exist_ok=True)
    out = open(PLANS, "a")

    async def one(item):
        nonlocal done, errors
        async with sem:
            try:
                p = await graph.plan(model, law_query.item_text(item), item["lang"])
            except Exception as e:  # noqa: BLE001  one failed call must not stop the rest
                p = {"articles": [], "keywords": [], "error": repr(e)[:500]}
            line = json.dumps({"id": item["id"], "model": MODEL, "prompt_sha": sha, "plan": p}, ensure_ascii=False)
            assert json.loads(line)["id"] == item["id"]
            out.write(line + "\n")
            out.flush()
            done += 1
            errors += bool(p.get("error"))
            if done % 50 == 0:
                print(f"  {done}/{len(todo)}", flush=True)

    await asyncio.gather(*(one(i) for i in todo))
    out.close()
    print(f"{len(load_plans())} plans in {PLANS.relative_to(ROOT)}; errors this run: {errors}")


def hops(g: graph.GraphIndex, seeds: set[int], targets: set[int], as_of: str, depth: int = 2) -> dict[int, int]:
    """Distance (1..depth) from the seed set to each target over the year's edges, both directions."""
    d1, d2 = g._days(as_of)
    m = (g.evf <= d2) & (g.evt >= d1)
    a, b = np.concatenate([g.src[m], g.dst[m]]), np.concatenate([g.dst[m], g.src[m]])
    frontier, seen, dist = set(seeds), set(seeds), {}
    for d in range(1, depth + 1):
        nxt = set(b[np.isin(a, list(frontier))].tolist()) - seen
        for t in targets & nxt:
            dist[t] = d
        seen |= nxt
        frontier = nxt
    return dist


def seeds_of(rec: dict, g: graph.GraphIndex) -> set[int]:
    return {g.id[k] for k in rec["named"]} | {g.id[k] for hits in rec["labels"] for k in hits}


def measure():
    g, law, plans = graph.index(), law_index(), load_plans()
    items = [i for i in dev_items() if i["id"] in plans]
    variants = ["named", "labels", "entry", "graph@15", "graph@20", "graph@30"] + [
        "grid " + ", ".join(f"{k}={v}" for k, v in x.items() if DEFAULT[k] != v) for x in GRID]
    hits, all_hits, reach, rows = Counter(), Counter(), Counter(), []
    n_gold = n_items = 0
    for n, it in enumerate(items, 1):
        if n % 100 == 0:
            print(f"  {n}/{len(items)}", flush=True)
        text, lang, year, p = law_query.item_text(it), it["lang"], str(it["as_of"]), plans[it["id"]]["plan"]
        gl = [tuple(x) for x in it["gold"] if law.article(x[0], x[1], lang, year)]
        if not gl:
            continue
        n_gold += len(gl)
        n_items += 1
        res = {}
        for entry in ("named", "labels", "both"):
            _, rec = g.retrieve(text, lang, year, p, k_fedlex=0, k_other=0, entry=entry)
            keys = seeds_of(rec, g)
            res["entry" if entry == "both" else entry] = [{"source": "fedlex", "sr": g.key[i].split(":")[0],
                                                           "art": g.key[i].split(":")[1]} for i in keys
                                                          if g.fedlex[i]]
            if entry == "both":
                seeds = keys
        out30, rec30 = g.retrieve(text, lang, year, p, k_fedlex=30, k_other=0, **DEFAULT)
        fed30 = [x for x in out30 if x["source"] == "fedlex"]
        res["graph@15"], res["graph@20"], res["graph@30"] = fed30[:15], fed30[:20], fed30
        for name, x in zip(variants[6:], GRID):
            res[name] = g.retrieve(text, lang, year, p, k_fedlex=20, k_other=0, **x)[0]
        row = {"id": it["id"], "gold": [" ".join(x) for x in gl], "found": {}}
        for v in variants:
            f = found(res[v], gl)
            hits[v] += len(f)
            all_hits[v] += len(f) == len(gl)
            row["found"][v] = [" ".join(x) for x in f]
        missed = {g.id.get(f"{sr}:{art}") for sr, art in gl} - {None}
        missed -= {g.id[f"{sr}:{art}"] for sr, art in found(res["graph@20"], gl)}
        dist = hops(g, seeds, missed - seeds, year)
        for t in missed:
            reach["seed (ranked out)" if t in seeds else {1: "1 hop", 2: "2 hops"}.get(dist.get(t), "further / none")] += 1
        row["graph@20"] = [x["ref"] for x in res["graph@20"]]
        row["named"] = rec30["named"]
        row["labels"] = rec30["labels"]
        rows.append(row)
    lines = [f"# Structure-graph search on the development set ({len(items)} German items 2017-2024 citing an article)",
             "", f"Gold: {n_gold} cited articles in the corpus at the item's year, in {n_items} items. Plans: {MODEL}, "
             f"low effort ({len(plans)} cached). Defaults: {DEFAULT}. Baseline (BM25, law_search): "
             "fedlex+near@20 73%.", "",
             "| Variant | Articles found | Recall | Items with all found |", "|---|---|---|---|"]
    for v in variants:
        lines.append(f"| {v} | {hits[v]} | {hits[v] / n_gold:.0%} | {all_hits[v]} of {n_items} "
                     f"({all_hits[v] / n_items:.0%}) |")
    lines += ["", "Gold articles missed by graph@20, distance from the seeds over the year's citation edges:", "",
              ", ".join(f"{k} {v}" for k, v in reach.most_common())]
    OUT.mkdir(exist_ok=True)
    (OUT / "results.md").write_text("\n".join(lines) + "\n")
    (OUT / "items.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    args = sys.argv[1:]
    opt = lambda name, default: int(args[args.index(name) + 1]) if name in args else default  # noqa: E731
    if args and args[0] == "plans":
        asyncio.run(make_plans(opt("--limit", None), opt("--workers", 32)))
    elif args and args[0] == "measure":
        measure()
    else:
        sys.exit(__doc__)
