"""Measure the law search alone (phase 3 step 4): are the articles cited in the official solution among the passages
the search returns? Development items only (German, 2017-2024, benchmark/v3); no grader, no answer model.

Gold: articles cited in an item's official solution with their act ("Art. 34a Abs. 2 BVG", "EOG Art. 19 Abs. 1",
"ATSG 66"); citations without an act are left out. Solutions cite no directive Rz, so only articles are measured.
A gold article not in the corpus at the item's year (e.g. VUV, not collected) counts apart.

One search plan per item (bot/sources/law_query.plan, Haiku, low effort), cached in law_search/plans.jsonl (one line per plan, written as it is made; an item with an error plan is
not retried: delete its line), so the
variants below are compared on the same plans without new model calls:
  question     BM25 on the question text alone (no model call)
  terms        BM25 on the model's terms alone
  named        the articles the model named
  merged@k     the three lists merged (RRF, one passage per reference), top k
  +cited       merged@15 plus the 5 articles most cited by its top passages
  fedlex@k     merged, but both BM25 lists over Fedlex only (acts and ordinances, no directives)
  fedlex+near@k  fedlex plus a fourth list: the articles within 2 numbers of each named one

Usage:
  uv run benchmark/analysis/law_search.py plans [--limit N] [--workers 32]   # model calls for items without a plan
  uv run benchmark/analysis/law_search.py measure                           # tables -> law_search/results.md
"""
import asyncio
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "collectors"))
from citations import ACTS, _NUM, find_citations  # noqa: E402

from bot.sources import law_query  # noqa: E402
from bot.sources.law import index  # noqa: E402

OUT = Path(__file__).resolve().parent / "law_search"
PLANS = OUT / "plans.jsonl"
MODEL = "claudecode/haiku"
_ACT = "|".join(sorted((re.escape(a).replace(r"\ ", r"\s?") for a in ACTS if a not in ("BV", "CC", "CO")),
                       key=len, reverse=True))
ACT_FIRST = re.compile(r"\b(?P<act>" + _ACT + r")\s+(?:Art\.|Artikel)?\s*(?P<art>" + _NUM + r")\b(?!\s*(?:Jahr|Monat|Tag|Woche|Prozent|%|Franken|CHF|Fr\.|Rappen|Punkt|Pt))")


def norm_act(a: str) -> str:
    a = re.sub(r"\s+", " ", a)
    return a if a in ACTS else re.sub(r"(\D)(\d)$", r"\1 \2", a)


def gold(text: str) -> set[tuple[str, str]]:
    out = {(c["sr"], c["art"]) for c in find_citations(text) if c["sr"]}
    for m in ACT_FIRST.finditer(text):
        act = norm_act(m.group("act"))
        if act in ACTS:
            out.add((ACTS[act], re.sub(r"\s+", "", m.group("art"))))
    return out


def dev_items() -> list[dict]:
    items = [json.loads(line) for line in open(ROOT / "benchmark" / "v3" / "items.jsonl")]
    items = [i for i in items if i["lang"] == "de" and str(i["as_of"]) < "2025"]
    for i in items:
        i["gold"] = sorted(gold((i.get("answer") or "")))
    return [i for i in items if i["gold"]]


def load_plans() -> dict:
    return {json.loads(line)["id"]: json.loads(line) for line in open(PLANS)} if PLANS.exists() else {}


async def make_plans(limit: int | None, workers: int):
    from inspect_ai.model import get_model
    from bot import claude_code_model  # noqa: F401
    model = get_model(MODEL, effort="low")
    sha = hashlib.sha256(law_query.PLAN_PROMPT.encode()).hexdigest()[:12]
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
                p = await law_query.plan(model, law_query.item_text(item), item["lang"])
            except Exception as e:  # noqa: BLE001  one failed call must not stop the rest
                p = {"terms": [], "articles": [], "rz": [], "error": repr(e)[:500]}
            line = json.dumps({"id": item["id"], "model": MODEL, "prompt_sha": sha, "plan": p}, ensure_ascii=False)
            assert json.loads(line)["id"] == item["id"]
            out.write(line + "\n")  # each plan is kept as soon as it is made
            out.flush()
            done += 1
            errors += bool(p.get("error"))
            if done % 50 == 0:
                print(f"  {done}/{len(todo)}", flush=True)

    await asyncio.gather(*(one(i) for i in todo))
    out.close()
    print(f"{len(load_plans())} plans in {PLANS.relative_to(ROOT)}; errors this run: {errors}")


def found(passages: list[dict], g: list) -> set:
    have = {(p["sr"], re.sub(r"\s+", "", p["art"] or "")) for p in passages if p["source"] == "fedlex"}
    return {tuple(x) for x in g} & have


VARIANTS = ["question@15", "terms@15", "named", "merged@5", "merged@10", "merged@15", "merged@30", "+cited",
            "fedlex@15", "fedlex@30", "fedlex+near@15", "fedlex+near@20", "fedlex+near@30"]


def variants(text: str, lang: str, year: str, p: dict) -> dict[str, list[dict]]:
    """Each variant's passages; the lists are searched once per source scope and fused per variant."""
    al = law_query.gather(text, lang, year, p)
    fl = law_query.gather(text, lang, year, p, sources=["fedlex"], near=2)
    three = {k: fl[k] for k in ("question", "terms", "named")}
    res = {"question@15": al["question"][:15], "terms@15": al["terms"][:15], "named": al["named"]}
    m30 = law_query.fuse(al, 30)
    for k in (5, 10, 15, 30):
        res[f"merged@{k}"] = m30[:k]
    res["+cited"] = m30[:15] + law_query.cited_articles(m30[:15], lang, year, 5)
    f30, n30 = law_query.fuse(three, 30), law_query.fuse(fl, 30)
    res["fedlex@15"], res["fedlex@30"] = f30[:15], f30
    res["fedlex+near@15"], res["fedlex+near@20"], res["fedlex+near@30"] = n30[:15], n30[:20], n30
    return res


def measure():
    law, plans, items = index(), load_plans(), dev_items()
    items = [i for i in items if i["id"] in plans]
    hits, per_item, absent = Counter(), [], Counter()
    n_gold = items_all = 0
    all_hits = Counter()
    for n, it in enumerate(items, 1):
        if n % 100 == 0:
            print(f"  {n}/{len(items)}", flush=True)
        text, lang, year, p = law_query.item_text(it), it["lang"], str(it["as_of"]), plans[it["id"]]["plan"]
        g = [tuple(x) for x in it["gold"] if law.article(x[0], x[1], lang, year)]
        absent.update(f"{x[0]} {x[1]}" for x in it["gold"] if tuple(x) not in g)
        if not g:
            continue
        n_gold += len(g)
        items_all += 1
        res = variants(text, lang, year, p)
        row = {"id": it["id"], "gold": [" ".join(x) for x in g], "found": {}}
        for v in VARIANTS:
            f = found(res[v], g)
            hits[v] += len(f)
            all_hits[v] += len(f) == len(g)
            row["found"][v] = [" ".join(x) for x in f]
        row["merged@15"] = [r["ref"] for r in res["merged@15"]]
        row["fedlex+near@20"] = [r["ref"] for r in res["fedlex+near@20"]]
        row["named"] = [f"{a['art']} {a['act']}" for a in p["articles"]]
        per_item.append(row)
    sr_name = {v: k for k, v in reversed(list(ACTS.items()))}
    lines = [f"# Law search on the development set ({len(items)} German items 2017-2024 citing an article)", "",
             f"Gold: {n_gold} cited articles in the corpus at the item's year, in {items_all} items. "
             f"Plans: {MODEL}, low effort ({len(plans)} cached).", "",
             "| Variant | Articles found | Recall | Items with all found |", "|---|---|---|---|"]
    for v in VARIANTS:
        lines.append(f"| {v} | {hits[v]} | {hits[v] / n_gold:.0%} | {all_hits[v]} of {items_all} ({all_hits[v] / items_all:.0%}) |")
    lines += ["", "Cited articles not in the corpus at the item's year (left out above):", "",
              ", ".join(f"{k} ({sr_name.get(k.split()[0], '?')}) ×{n}" for k, n in absent.most_common(40)) or "none"]
    # misses of merged@15 by act
    miss_act, gold_act = Counter(), Counter()
    for r in per_item:
        for x in r["gold"]:
            act = sr_name.get(x.split()[0], x.split()[0])
            gold_act[act] += 1
            if x not in r["found"]["fedlex+near@20"]:
                miss_act[act] += 1
    lines += ["", "fedlex+near@20 by act (gold, missed):", "",
              ", ".join(f"{a} {gold_act[a]}/{miss_act[a]}" for a, _ in gold_act.most_common())]
    OUT.mkdir(exist_ok=True)
    (OUT / "results.md").write_text("\n".join(lines) + "\n")
    (OUT / "items.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in per_item) + "\n")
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
