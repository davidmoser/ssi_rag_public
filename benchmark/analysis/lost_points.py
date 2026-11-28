"""Phase 6 step 3: why points are lost. For every item and run below full points, one cause.

Runs: the two haiku-dense-rag baseline runs on the 2024 development items plus the 2023 BV paper (RUNS below).
Causes (one per item and run, the one whose fix would have earned the points):
  search      the decisive rule (article, Rz, method, figure source) is not in the passages of the prompt
  answer      it is in the passages, but the answer misread, ignored or misapplied it, or left elements out
  figure      a wrong amount or yearly figure, or a calculation / rounding error with the right method
  material    needs material the bot cannot have: an exam annex or table, the result of an earlier part that the
              exam does not give, case law or practice outside the corpus
  grader      the answer is right or as defensible as the solution: grader too strict, or the solution wrong
  bug         benchmark bug, set by hand only: a split item keeps the whole question's points as the grader's
              maximum, so an answer that meets the itemised solution scores e.g. 0.5 (fixed in a benchmark v4)

`prepare` (no model calls) writes lost_points/items.jsonl: per item and run the prompt the bot saw, its answer, the
grader's explanation, the official solution, and the articles the solution cites with whether they were among the
passages (gold_in_prompt) and in the corpus at the exam year (gold_in_corpus). `classify` asks Haiku (Claude Code,
subscription) for the cause, cached in lost_points/causes.jsonl (one line per item and run, written as it is made; a
line with an error is retried on the next call). `report` writes lost_points/results.md. Hand checks go into
lost_points/hand.jsonl ({"key": ..., "cause": ..., "note": ...}) and override the model's cause in the report.

Development items only. Usage:
  uv run benchmark/analysis/lost_points.py prepare
  uv run benchmark/analysis/lost_points.py classify [--limit N] [--workers 10]
  uv run benchmark/analysis/lost_points.py report
  ... --set opus                 the same for opus-dense-rag (step 6; files *_opus)
  uv run benchmark/analysis/lost_points.py compare   # Haiku and Opus side by side -> lost_points/compare_opus.md
"""
import argparse
import asyncio
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from law_search import gold  # noqa: E402

OUT = Path(__file__).resolve().parent / "lost_points"
ITEMS, CAUSES, HAND = OUT / "items.jsonl", OUT / "causes.jsonl", OUT / "hand.jsonl"
LOGS = ROOT / "benchmark" / "logs"
RUNS = {"run1": "2026-11-19T16-27-24-00-00_ssi-rag-v3_aW2E4eh7sWMGrb897jiDBw.eval",
        "run2": "2026-11-19T16-37-05-00-00_ssi-rag-v3_ZkT86VGj9nQGq8b7Szwy7z.eval"}
# step 6: the same analysis for opus-dense-rag (same passages, Opus answers); files with the suffix _opus
SETS = {"haiku": ("haiku-dense-rag", RUNS, ""),
        "opus": ("opus-dense-rag", {"opus": "2026-11-20T15-12-10-00-00_ssi-rag-v3_4FEKk9Eu2LHaBpSWCeeZbu.eval"}, "_opus")}
MODEL = "claudecode/haiku"
CAUSE_NAMES = ["search", "answer", "figure", "material", "grader", "bug"]
LABELS = {"answer": "answer: the rule was in the passages or is basic, but misread, misapplied or left out",
          "search": "search: the decisive rule was not in the passages",
          "grader": "grader or solution (benchmark)",
          "material": "material the bot cannot have (annex tables, current politics)",
          "figure": "figure or calculation with the right method",
          "bug": "benchmark bug: split item keeps the whole question's points"}

PROMPT = """You analyse why a retrieval-augmented chatbot lost points on a Swiss social insurance exam question \
(Berufsprüfung Sozialversicherungs-Fachleute, exam year {year}). The bot got passages from a law corpus (Fedlex acts \
and ordinances, BSV directives, leaflets) put before the question, then answered. A grader compared the answer with \
the official solution.

Choose ONE cause for the lost points: the one whose fix would most likely have earned them.
- search: the decisive rule (article, directive Rz, method, figure source) is NOT in the passages below.
- answer: the decisive rule IS in the passages (or is basic knowledge), but the answer misread, ignored or misapplied \
it, misread the question, or left required elements out.
- figure: the method is right, but an amount, yearly figure or rate is wrong, or the arithmetic / rounding is.
- material: the item needs something the bot cannot have: an exam annex or table (pension tables, EO table), the \
result of an earlier part that the exam does not give, case law, or practice not in written law.
- grader: the answer is correct or as defensible as the official solution (grader too strict, or answer format \
only), or the official solution itself is wrong or outdated.

Facts checked by script: {gold_line}

=== PROMPT THE BOT SAW (passages, then the question) ===
{prompt}

=== THE BOT'S ANSWER ===
{answer}

=== OFFICIAL SOLUTION ===
{solution}

=== GRADER ===
Score {score:.2f} of 1. {explanation}

Reply with JSON only, no other text:
{{"cause": "search|answer|figure|material|grader", "decisive": "<the rule, article or figure the points hinge on, \
short>", "in_passages": "yes|no|partly", "note": "<one sentence in English: what went wrong>"}}"""


def use_set(name: str):
    """Point RUNS, SYSTEM and the output files at a run set (default haiku: the step 3 files)."""
    global SYSTEM, RUNS, ITEMS, CAUSES, HAND, RESULTS
    SYSTEM, RUNS, suffix = SETS[name]
    ITEMS, CAUSES, HAND = (OUT / f"{n}{suffix}.jsonl" for n in ("items", "causes", "hand"))
    RESULTS = OUT / f"results{suffix}.md"


def _score(s) -> float:
    v = list(s.scores.values())[0].value
    return float(v if isinstance(v, (int, float)) else v.get("score"))


def prepare():
    from inspect_ai.log import read_eval_log

    from bot.sources.law import index
    law = index()
    runs = {name: {s.id: s for s in read_eval_log(str(LOGS / path)).samples} for name, path in RUNS.items()}
    ids = sorted(set.intersection(*(set(r) for r in runs.values())))
    rows = []
    for sid in ids:
        samples = {name: r[sid] for name, r in runs.items()}
        if all(_score(s) >= 0.999 for s in samples.values()):
            continue
        meta = next(iter(samples.values())).metadata
        year = str(meta["as_of"])
        g = sorted(gold(meta.get("answer") or ""))
        for name, s in samples.items():
            if s.error or _score(s) >= 0.999:
                continue
            trace = next(t for t in s.metadata["bot_trace"] if t["step"] == "dense_rag")
            have = {(p["sr"], re.sub(r"\s+", "", p["art"] or "")) for p in law.by_pids(trace["pids"])
                    if p["source"] == "fedlex"}
            rows.append({
                "key": f"{sid}|{name}", "id": sid, "run": name, "year": year, "subject": meta["subject"],
                "kind": meta["kind"], "weight": meta["weight"], "score": _score(s),
                "lost": round(meta["weight"] * (1 - _score(s)), 4),
                "scores": {n: _score(x) for n, x in samples.items()},
                "prompt": next(m.text for m in s.messages if m.role == "user"),
                "answer": s.output.completion,
                "explanation": list(s.scores.values())[0].explanation or "",
                "solution": "\n".join(x for x in [
                    ("Correct option(s): " + ", ".join(meta["correct"])) if meta.get("correct") else "",
                    meta.get("answer") or "", ("Marking notes: " + meta["notes"]) if meta.get("notes") else ""] if x),
                "refs": trace["refs"],
                "gold": [list(x) for x in g],
                "gold_in_prompt": [list(x) for x in g if tuple(x) in have],
                "gold_in_corpus": [list(x) for x in g if law.article(x[0], x[1], "de", year)],
                "issues": meta.get("issues") or "",
            })
    OUT.mkdir(exist_ok=True)
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    assert len([json.loads(x) for x in text.splitlines()]) == len(rows)
    ITEMS.write_text(text)
    print(f"{len(rows)} item-runs below full points ({len({r['id'] for r in rows})} items) -> {ITEMS.relative_to(ROOT)}")


def gold_line(r: dict) -> str:
    if not r["gold"]:
        return "the official solution cites no article with its act."
    fmt = lambda xs: ", ".join(f"Art. {a} (SR {sr})" for sr, a in xs) or "none"  # noqa: E731
    return (f"the official solution cites {fmt(r['gold'])}; of these in the passages: {fmt(r['gold_in_prompt'])}; "
            f"in the corpus at all: {fmt(r['gold_in_corpus'])}.")


def load(path: Path) -> dict:
    return {json.loads(x)["key"]: json.loads(x) for x in open(path)} if path.exists() else {}


def parse(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    d = json.loads(m.group(0)) if m else {}
    if d.get("cause") not in CAUSE_NAMES:
        raise ValueError(f"no valid cause in: {text[:300]!r}")
    return d


async def classify(limit: int | None, workers: int):
    from inspect_ai.model import get_model
    from bot import claude_code_model  # noqa: F401  registers claudecode/<model>
    model = get_model(MODEL, effort="medium")
    items = [json.loads(x) for x in open(ITEMS)]
    have = {k: v for k, v in load(CAUSES).items() if not v.get("error")}
    todo = [r for r in items if r["key"] not in have][:limit]
    print(f"{len(todo)} to classify ({len(have)} cached), {workers} at a time", flush=True)
    sem, done = asyncio.Semaphore(workers), 0
    results = dict(have)

    async def one(r):
        nonlocal done
        async with sem:
            prompt = PROMPT.format(year=r["year"], gold_line=gold_line(r), prompt=r["prompt"], answer=r["answer"],
                                   solution=r["solution"], score=r["score"], explanation=r["explanation"])
            try:
                out = await model.generate(prompt)
                d = parse(out.completion)
            except Exception as e:  # noqa: BLE001  one failed call must not stop the rest
                d = {"error": repr(e)[:500]}
            results[r["key"]] = {"key": r["key"], "model": MODEL, **d}
            done += 1
            if done % 20 == 0:
                print(f"  {done}/{len(todo)}", flush=True)

    await asyncio.gather(*(one(r) for r in todo))
    text = "".join(json.dumps(results[r["key"]], ensure_ascii=False) + "\n" for r in items if r["key"] in results)
    assert all(json.loads(x)["key"] for x in text.splitlines())
    CAUSES.write_text(text)
    errors = sum(1 for v in results.values() if v.get("error"))
    print(f"{len(results)} causes in {CAUSES.relative_to(ROOT)}; errors: {errors}")


def report():
    items = [json.loads(x) for x in open(ITEMS)]
    model, hand = load(CAUSES), load(HAND)
    total = {}  # all weighted points of the runs, for shares of the whole
    from inspect_ai.log import read_eval_log
    for name, path in RUNS.items():
        total[name] = sum(s.metadata["weight"] for s in read_eval_log(str(LOGS / path)).samples)
    n_runs = len(RUNS)
    cause = {r["key"]: (hand.get(r["key"]) or model.get(r["key"]) or {}).get("cause", "unclassified") for r in items}
    lost = Counter()
    by_subject = defaultdict(Counter)
    by_kind = defaultdict(Counter)
    n_items = Counter()
    for r in items:
        c = cause[r["key"]]
        lost[c] += r["lost"] / n_runs
        by_subject[r["subject"]][c] += r["lost"] / n_runs
        by_kind[r["kind"]][c] += r["lost"] / n_runs
        n_items[c] += 1
    points = sum(total.values()) / n_runs
    all_lost = sum(lost.values())
    names = CAUSE_NAMES + (["unclassified"] if lost["unclassified"] else [])
    agree = [k for k in hand if k in model]
    same = sum(1 for k in agree if hand[k]["cause"] == model[k].get("cause"))
    with_gold = [r for r in items if r["gold"]]
    out = [f"# Lost points by cause (phase 6 step {3 if SYSTEM == 'haiku-dense-rag' else 6})", "",
           f"`{SYSTEM}`, runs {', '.join(RUNS)} on the 2024 development items + 2023 BV "
           f"({len({r['id'] for r in items})} items below full points in a run, {len(items)} item-runs). "
           f"Points are exam-weighted, mean of the {n_runs} runs: {all_lost:.1f} of {points:.1f} lost "
           f"({100 * all_lost / points:.1f}%). Causes: Haiku first pass ({MODEL}), {len(hand)} item-runs checked by "
           f"hand (hand cause wins; agreement with Haiku {same} of {len(agree)}).", "",
           "| Cause | Item-runs | Points lost | Share of lost | Share of all points |", "|---|---|---|---|---|"]
    for c in names:
        out.append(f"| {c} | {n_items[c]} | {lost[c]:.1f} | {100 * lost[c] / all_lost:.0f}% | "
                   f"{100 * lost[c] / points:.1f}% |")
    out += ["", "Points lost by subject and cause:", "",
            "| Subject | " + " | ".join(names) + " | all |", "|---" * (len(names) + 2) + "|"]
    for s in sorted(by_subject, key=lambda s: -sum(by_subject[s].values())):
        out.append(f"| {s} | " + " | ".join(f"{by_subject[s][c]:.1f}" for c in names)
                   + f" | {sum(by_subject[s].values()):.1f} |")
    out += ["", "Points lost by question kind and cause:", "",
            "| Kind | " + " | ".join(names) + " | all |", "|---" * (len(names) + 2) + "|"]
    for k in sorted(by_kind, key=lambda k: -sum(by_kind[k].values())):
        out.append(f"| {k} | " + " | ".join(f"{by_kind[k][c]:.1f}" for c in names)
                   + f" | {sum(by_kind[k].values()):.1f} |")
    inp = [r for r in with_gold if r["gold_in_prompt"]]
    allin = [r for r in with_gold if len(r["gold_in_prompt"]) == len(r["gold"])]
    out += ["", "Cited articles (script check, no model): of the item-runs whose solution cites an article with its "
            f"act ({len(with_gold)}), {len(allin)} had all cited articles among the passages, {len(inp)} at least "
            f"one, {len(with_gold) - len(inp)} none. Cause by that:", "",
            "| Cited articles in prompt | " + " | ".join(names) + " |", "|---" * (len(names) + 1) + "|"]
    for label, rows in [("all", allin), ("some", [r for r in inp if r not in allin]),
                        ("none", [r for r in with_gold if not r["gold_in_prompt"]]),
                        ("solution cites none", [r for r in items if not r["gold"]])]:
        cnt = Counter(cause[r["key"]] for r in rows)
        out.append(f"| {label} ({len(rows)}) | " + " | ".join(str(cnt[c]) for c in names) + " |")
    RESULTS.write_text("\n".join(out) + "\n")
    print("\n".join(out))


def compare():
    """Haiku (step 3) and Opus (step 6) side by side: lost points by cause, and per Haiku cause what Opus loses on
    the same items and why. Points of 100 of all weighted points; Haiku mean of its runs."""
    def causes_of(name):
        use_set(name)
        items = [json.loads(x) for x in open(ITEMS)]
        model, hand = load(CAUSES), load(HAND)
        per_item = defaultdict(Counter)  # id -> cause -> weighted points lost (mean of runs)
        n = Counter()
        for r in items:
            c = (hand.get(r["key"]) or model.get(r["key"]) or {}).get("cause", "unclassified")
            per_item[r["id"]][c] += r["lost"] / len(RUNS)
            n[c] += 1
        return per_item, n, len(RUNS)
    from inspect_ai.log import read_eval_log
    total = sum(s.metadata["weight"] for s in read_eval_log(str(LOGS / SETS["haiku"][1]["run1"])).samples)
    pct = lambda x: 100 * x / total  # noqa: E731
    h, hn, hruns = causes_of("haiku")
    o, on, _ = causes_of("opus")
    names = ["answer", "search", "grader", "bug", "material", "figure"] + (["unclassified"] if hn["unclassified"] or on["unclassified"] else [])
    hl = {c: sum(v[c] for v in h.values()) for c in names}
    ol = {c: sum(v[c] for v in o.values()) for c in names}
    out = ["# Lost points by cause: Haiku and Opus with the same passages (phase 6 steps 3 and 6)", "",
           "`haiku-dense-rag` (2 runs, mean) and `opus-dense-rag` (1 run): the same dense passages, prompt and grader, "
           "only the answering model differs. One cause per lost item-run (Haiku classifier, hand checks win). "
           "Points of 100 (all weighted points of the 394 items).", "",
           "Answers = answers below full points per run (Haiku: mean of its 2 runs).", "",
           "| Cause | Haiku answers | Haiku points lost | Haiku share of lost | Opus answers | Opus points lost | "
           "Opus share of lost |", "|---|---|---|---|---|---|---|"]
    th, to = sum(hl.values()), sum(ol.values())
    for c in names:
        out.append(f"| {LABELS.get(c, c)} | {hn[c] / hruns:g} | {pct(hl[c]):.1f} | {100 * hl[c] / th:.0f}% | {on[c]} | "
                   f"{pct(ol[c]):.1f} | {100 * ol[c] / to:.0f}% |")
    out.append(f"| all | {sum(hn.values()) / hruns:g} | {pct(th):.1f} | 100% | {sum(on.values())} | {pct(to):.1f} | 100% |")
    # per Haiku cause: Opus's losses on the same items, by Opus cause
    main = lambda cnt: max(cnt, key=cnt.get) if cnt else "full"  # noqa: E731
    rows = names + ["full"]
    out += ["", "By the item's main Haiku cause (the cause with most of its lost points; full = Haiku lost nothing): "
            "what Haiku lost there, and what Opus loses on the same items, by Opus cause.", "",
            "| Haiku cause | Items | Haiku lost | Opus lost | " + " | ".join(f"Opus {c}" for c in names)
            + " | Opus full points |", "|---" * (len(names) + 5) + "|"]
    ids = set(h) | set(o)
    for hc in rows:
        sel = [i for i in ids if main(h.get(i, {})) == hc]
        if hc == "full":
            sel = [i for i in o if i not in h]
            n_items = "–"
        else:
            n_items = str(len(sel))
        cells = [f"{pct(sum(o.get(i, {}).get(c, 0) for i in sel)):.1f}" for c in names]
        full = sum(1 for i in sel if i not in o)
        out.append(f"| {hc} | {n_items} | {pct(sum(sum(h.get(i, {}).values()) for i in sel)):.1f} | "
                   f"{pct(sum(sum(o.get(i, {}).values()) for i in sel)):.1f} | " + " | ".join(cells)
                   + f" | {full if hc != 'full' else '–'} |")
    path = OUT / "compare_opus.md"
    path.write_text("\n".join(out) + "\n")
    print("\n".join(out))


def lost_by_cause() -> dict[str, dict[str, float]]:
    """Points of 100 lost per cause, per run set (Haiku: mean of its runs); hand checks win. For the write-up."""
    from inspect_ai.log import read_eval_log
    total = sum(s.metadata["weight"] for s in read_eval_log(str(LOGS / SETS["haiku"][1]["run1"])).samples)
    out = {}
    for name in SETS:
        use_set(name)
        model, hand = load(CAUSES), load(HAND)
        lost = Counter()
        for x in open(ITEMS):
            r = json.loads(x)
            lost[(hand.get(r["key"]) or model.get(r["key"]) or {}).get("cause", "unclassified")] += r["lost"] / len(RUNS)
        out[name] = {c: 100 * v / total for c, v in lost.items()}
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["prepare", "classify", "report", "compare"])
    ap.add_argument("--set", default="haiku", choices=list(SETS), help="run set: haiku (step 3) or opus (step 6)")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--workers", type=int, default=10)
    a = ap.parse_args()
    use_set(a.set)
    if a.cmd == "compare":
        compare()
    elif a.cmd == "prepare":
        prepare()
    elif a.cmd == "classify":
        asyncio.run(classify(a.limit, a.workers))
    else:
        report()
