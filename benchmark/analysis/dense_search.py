"""Measure the phase 5 searches alone on the recall set of law_search.py: are the articles cited in the official
solution among the Fedlex passages a search returns? Development items only, no answer model, no model calls: the
search plans (Haiku) come from law_search/plans.jsonl, the question embeddings from concept_search/questions.npz.

Variants (k Fedlex articles, valid in the item's year, one per reference):
  bm25-question@k   BM25 on the question text alone (no model call)
  bm25@k            the haiku-law-rag search: question, plan terms, named articles + neighbours (RRF)
  dense@k           question embedding, cosine over all German passages (bot/sources/dense.py)
  hybrid@k          the bm25 lists and the dense list (top PER_LIST), RRF
  hybrid-dense2@k   the same with the dense list weighted 2 (hybrid-dense3: 3)
  hybrid-noplan@k   bm25-question and dense, RRF (no model call)

Also others.md: for 15 random items the 5 directive / OAK / leaflet passages of bm25 and dense, for a check by hand.

Usage:
  uv run benchmark/analysis/dense_search.py measure     # -> dense_search/results.md, items.jsonl, others.md
"""
import json
import random
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from concept_search import qvecs  # noqa: E402
from law_search import dev_items, found, load_plans  # noqa: E402

from bot.sources import dense, law_query  # noqa: E402
from bot.sources.law import index as law_index  # noqa: E402

OUT = Path(__file__).resolve().parent / "dense_search"
PER_LIST = 30
KS = (10, 20, 30)
OTHER = ["bsv_vollzug", "oak_bv", "ahv_iv_merkblaetter"]
NAMES = ["bm25-question", "bm25", "dense", "hybrid", "hybrid-dense2", "hybrid-dense3", "hybrid-noplan"]


def measure():
    law, plans, qv, dx = law_index(), load_plans(), qvecs(), dense.index("de")
    items = [i for i in dev_items() if i["id"] in plans and i["id"] in qv]
    variants = [f"{n}@{k}" for n in NAMES for k in KS]
    hits, all_hits, rows = Counter(), Counter(), []
    n_gold = n_items = 0
    for n, it in enumerate(items, 1):
        if n % 100 == 0:
            print(f"  {n}/{len(items)}", flush=True)
        text, year, p = law_query.item_text(it), str(it["as_of"]), plans[it["id"]]["plan"]
        gl = [tuple(x) for x in it["gold"] if law.article(x[0], x[1], "de", year)]
        if not gl:
            continue
        n_gold += len(gl)
        n_items += 1
        bm = law_query.gather(text, "de", year, p, PER_LIST, ["fedlex"], near=2)
        dl = dx.search(qv[it["id"]], year, max(PER_LIST, max(KS)), ["fedlex"])
        k = max(KS)
        full = {
            "bm25-question": law_query.fuse({"question": bm["question"]}, k),
            "bm25": law_query.fuse(bm, k),
            "dense": dl[:k],
            "hybrid": law_query.fuse({**bm, "dense": dl[:PER_LIST]}, k),
            "hybrid-dense2": law_query.fuse({**bm, "dense": dl[:PER_LIST]}, k, {"dense": 2.0}),
            "hybrid-dense3": law_query.fuse({**bm, "dense": dl[:PER_LIST]}, k, {"dense": 3.0}),
            "hybrid-noplan": law_query.fuse({"question": bm["question"], "dense": dl[:PER_LIST]}, k),
        }
        row = {"id": it["id"], "gold": [" ".join(x) for x in gl], "found": {}}
        for name, res in full.items():
            for kk in KS:
                fd = found(res[:kk], gl)
                v = f"{name}@{kk}"
                hits[v] += len(fd)
                all_hits[v] += len(fd) == len(gl)
                row["found"][v] = [" ".join(x) for x in fd]
        row["dense@20"] = [r["ref"] for r in full["dense"][:20]]
        row["hybrid@20"] = [r["ref"] for r in full["hybrid"][:20]]
        rows.append(row)
    lines = [f"# Phase 5 searches on the development set ({len(items)} German items 2017-2024 citing an article)", "",
             f"Gold: {n_gold} cited articles in the corpus at the item's year, in {n_items} items. Fedlex passages "
             f"only; BM25 plans: Haiku, low effort (law_search/plans.jsonl); dense: Qwen3-Embedding-8B over all "
             f"German passages; RRF lists {PER_LIST} deep.", "",
             "| Variant | Articles found | Recall | Items with all found |", "|---|---|---|---|"]
    for v in variants:
        lines.append(f"| {v} | {hits[v]} | {hits[v] / n_gold:.1%} | {all_hits[v]} of {n_items} "
                     f"({all_hits[v] / n_items:.0%}) |")
    # which method alone finds what at 20
    only_b = sum(len(set(r["found"]["bm25@20"]) - set(r["found"]["dense@20"])) for r in rows)
    only_d = sum(len(set(r["found"]["dense@20"]) - set(r["found"]["bm25@20"])) for r in rows)
    either = sum(len(set(r["found"]["dense@20"]) | set(r["found"]["bm25@20"])) for r in rows)
    lines += ["", f"At 20: found by bm25 only {only_b}, by dense only {only_d}, by either {either} "
              f"({either / n_gold:.1%}; the ceiling of a perfect merge of the two top-20 lists)."]
    OUT.mkdir(exist_ok=True)
    (OUT / "results.md").write_text("\n".join(lines) + "\n")
    (OUT / "items.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    print("\n".join(lines))
    others(items, plans, qv, dx)


def others(items, plans, qv, dx):
    """15 random items: the 5 non-Fedlex passages of bm25 (as in haiku-law-rag) and of dense."""
    out = ["# Directive / OAK / leaflet passages, 5 per search, 15 random development items", ""]
    for it in random.Random(5).sample(items, 15):
        text, year, p = law_query.item_text(it), str(it["as_of"]), plans[it["id"]]["plan"]
        bm, _ = law_query.retrieve(text, "de", year, {**p, "articles": []}, k=5, sources=OTHER)
        dl = dx.search(qv[it["id"]], year, 5, OTHER)
        out += [f"## {it['id']}", "", "> " + text[:500].replace("\n", " "), "",
                "Solution: " + (it.get("answer") or "")[:400].replace("\n", " "), "",
                "BM25: " + "; ".join(f"{r['ref']} – {(r['heading'] or r['text'][:60])[:60]}" for r in bm), "",
                "Dense: " + "; ".join(f"{r['ref']} – {(r['heading'] or r['text'][:60])[:60]}" for r in dl), ""]
    (OUT / "others.md").write_text("\n".join(out))


if __name__ == "__main__":
    if sys.argv[1:] == ["measure"]:
        measure()
    else:
        sys.exit(__doc__)
