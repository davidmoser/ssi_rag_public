"""Measure the concept-graph search alone (phase 4 step 2) on the recall set of law_search.py: are the articles cited
in the official solution among the passages the graph picks? Development items only, no answer model.

Question embeddings (Nebius) are cached in concept_search/questions.npz, the triple filter (Haiku, low effort) in
concept_search/filters.jsonl, so all variants run on the same candidates and filter decisions. Variants (k articles):
  dense@k          question similarity to the passages alone (a plain embedding search)
  entry@k          the passages of the kept triples alone, no walk
  graph-nosyn@k    PageRank without synonym edges
  graph <table> <threshold>@k   PageRank with synonym edges: `syn` (phrases as written) or `syn_abbr`
                   (abbreviations written out), threshold 0.80 / 0.85 / 0.90
The graph has no OR and ZGB passages: their gold articles are counted (as missed) and listed apart.

Usage:
  uv run benchmark/analysis/concept_search.py embed                       # question embeddings (Nebius)
  uv run benchmark/analysis/concept_search.py filters [--limit N] [--workers 8]
  uv run benchmark/analysis/concept_search.py measure                     # -> concept_search/results.md, items.jsonl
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

from bot.sources import concept_query as cq  # noqa: E402
from bot.sources import law_query  # noqa: E402
from bot.sources.concept_embed import embed_queries  # noqa: E402
from bot.sources.law import index as law_index  # noqa: E402

OUT = Path(__file__).resolve().parent / "concept_search"
QEMB, FILTERS = OUT / "questions.npz", OUT / "filters.jsonl"
MODEL = "claudecode/haiku"
SYN = [(None, 0)] + [(t, th) for t in ("syn", "syn_abbr") for th in (0.8, 0.85, 0.9)]
OUTSIDE = {"220", "210"}  # OR, ZGB: not in the graph


def name(syn, th):
    return "graph-nosyn" if syn is None else f"graph {syn} {th:.2f}"


def qvecs() -> dict[str, np.ndarray]:
    z = np.load(QEMB)
    return dict(zip(z["ids"].tolist(), z["vec"].astype(np.float32)))


def embed():
    items = dev_items()
    have = qvecs() if QEMB.exists() else {}
    todo = [i for i in items if i["id"] not in have]
    for a in range(0, len(todo), 32):
        b = todo[a:a + 32]
        have.update(zip([i["id"] for i in b], embed_queries([law_query.item_text(i) for i in b])))
        print(f"  {a + len(b)}/{len(todo)}", flush=True)
    OUT.mkdir(exist_ok=True)
    ids = sorted(have)
    np.savez(QEMB, ids=np.array(ids), vec=np.stack([have[i] for i in ids]).astype(np.float16))
    print(f"{len(ids)} question embeddings in {QEMB.relative_to(ROOT)}")


def load_filters() -> dict:
    return {json.loads(line)["id"]: json.loads(line) for line in open(FILTERS)} if FILTERS.exists() else {}


async def make_filters(limit: int | None, workers: int):
    from inspect_ai.model import get_model
    from bot import claude_code_model  # noqa: F401
    model = get_model(MODEL, effort="low")
    sha = hashlib.sha256(cq.FILTER_PROMPT.encode()).hexdigest()[:12]
    ci, qv, have = cq.index(), qvecs(), load_filters()
    todo = [i for i in dev_items() if i["id"] not in have and i["id"] in qv][:limit]
    print(f"{len(todo)} items to filter ({len(have)} cached), {workers} at a time", flush=True)
    sem, n, errors = asyncio.Semaphore(workers), 0, 0
    out = open(FILTERS, "a")

    async def one(item):
        nonlocal n, errors
        cands = ci.candidates(qv[item["id"]])
        rec = {"id": item["id"], "model": MODEL, "prompt_sha": sha, "cands": cands}
        async with sem:
            try:
                rec["keep"] = await cq.filter_triples(model, law_query.item_text(item), cands)
            except Exception as e:  # noqa: BLE001  one failed call must not stop the rest
                rec["keep"], rec["error"] = [], repr(e)[:500]
                errors += 1
        line = json.dumps(rec, ensure_ascii=False)
        assert json.loads(line)["id"] == item["id"]
        out.write(line + "\n")
        out.flush()
        n += 1
        if n % 50 == 0:
            print(f"  {n}/{len(todo)} ({errors} errors)", flush=True)

    await asyncio.gather(*(one(i) for i in todo))
    out.close()
    print(f"{len(load_filters())} filters in {FILTERS.relative_to(ROOT)}; errors this run: {errors}")


def measure():
    ci, law, qv, filt = cq.index(), law_index(), qvecs(), load_filters()
    items = [i for i in dev_items() if i["id"] in filt and not filt[i["id"]].get("error")]
    variants = ["dense@20", "dense@30", "entry@20"] + [f"{name(s, t)}@{k}" for s, t in SYN for k in (20, 30)]
    hits, all_hits, rows, outside = Counter(), Counter(), [], Counter()
    n_gold = n_items = fallback = 0
    kept = Counter()
    for n, it in enumerate(items, 1):
        if n % 100 == 0:
            print(f"  {n}/{len(items)}", flush=True)
        year, f, q = str(it["as_of"]), filt[it["id"]], qv[it["id"]]
        gl = [tuple(x) for x in it["gold"] if law.article(x[0], x[1], it["lang"], year)]
        if not gl:
            continue
        n_gold += len(gl)
        n_items += 1
        outside.update(" ".join(x) for x in gl if x[0] in OUTSIDE)
        kept[len(f["keep"])] += 1
        res = {}
        d = ci.dense(q, year, 30)
        res["dense@20"], res["dense@30"] = d[:20], d
        res["entry@20"] = ci.entry(f["cands"], f["keep"], year, 20)
        for s, t in SYN:
            r, rec = ci.retrieve(q, f["cands"], f["keep"], year, k=30, syn=s, th=t)
            res[f"{name(s, t)}@20"], res[f"{name(s, t)}@30"] = r[:20], r
        fallback += rec["fallback"]
        row = {"id": it["id"], "gold": [" ".join(x) for x in gl], "found": {},
               "kept": [f["cands"][i]["text"] for i in f["keep"]], "seeds": rec["seeds"]}
        for v in variants:
            fd = found(res[v], gl)
            hits[v] += len(fd)
            all_hits[v] += len(fd) == len(gl)
            row["found"][v] = [" ".join(x) for x in fd]
        row["graph syn_abbr 0.80@20"] = [x["ref"] for x in res["graph syn_abbr 0.80@20"]]
        rows.append(row)
    lines = [f"# Concept-graph search on the development set ({len(items)} German items 2017-2024 citing an article)",
             "", f"Gold: {n_gold} cited articles in the corpus at the item's year, in {n_items} items; "
             f"{sum(outside.values())} of them in OR/ZGB, which the graph leaves out (counted as missed). Triple filter: "
             f"{MODEL}, low effort, top {cq.TOP_TRIPLES} candidates; triples kept per item: "
             + ", ".join(f"{k}: {v}" for k, v in sorted(kept.items()))
             + f" (no triple kept: passage similarity alone, {fallback} items). Baselines at 20 articles: BM25 "
             "(law_search fedlex+near@20) 73%, structure graph (graph_search graph@20) 64%.", "",
             "| Variant | Articles found | Recall | Items with all found |", "|---|---|---|---|"]
    for v in variants:
        lines.append(f"| {v} | {hits[v]} | {hits[v] / n_gold:.0%} | {all_hits[v]} of {n_items} "
                     f"({all_hits[v] / n_items:.0%}) |")
    OUT.mkdir(exist_ok=True)
    (OUT / "results.md").write_text("\n".join(lines) + "\n")
    (OUT / "items.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    args = sys.argv[1:]
    opt = lambda o, default: int(args[args.index(o) + 1]) if o in args else default  # noqa: E731
    if args and args[0] == "embed":
        embed()
    elif args and args[0] == "filters":
        asyncio.run(make_filters(opt("--limit", None), opt("--workers", 8)))
    elif args and args[0] == "measure":
        measure()
    else:
        sys.exit(__doc__)
