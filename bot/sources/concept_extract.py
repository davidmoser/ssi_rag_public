"""Concept graph (phase 4 step 2), stage 1: open triple extraction from law passages, as in HippoRAG 2.

Haiku reads one passage at a time and writes (subject, relation, object) triples, no fixed schema. Units: German
Fedlex passages valid since 2017 (index/law.sqlite), footnotes removed (graph.clean), identical texts of the same
article merged into one unit that keeps all its passage ids and validity intervals.

Output: index/concept/triples.jsonl, one line per unit (key = act + ref + text hash): ref, pids with validity,
triples, model, prompt sha, usage. Resumable: units already in the file are skipped; failed calls are written with
`error` and retried on the next start.

Usage:
  uv run bot/sources/concept_extract.py run [--acts ATSG,IVG | all] [--skip OR,ZGB] [--limit N] [--workers 20]
  uv run bot/sources/concept_extract.py stats             # units, triples, errors, usage per unit
  uv run bot/sources/concept_extract.py show "Art. 28 IVG"
"""
import asyncio
import hashlib
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from bot.sources.graph import clean  # noqa: E402
from bot.sources.law import DB as LAW_DB  # noqa: E402

OUT = ROOT / "index" / "concept" / "triples.jsonl"
MODEL = "claudecode/haiku"
SINCE = "2017-01-01"

PROMPT = """You extract a knowledge graph from Swiss social insurance law. You get one passage (an article of an act \
or ordinance, in German). Write every statement it makes as triples (subject, relation, object), in German.

Rules:
- Subject and object are short noun phrases (1-6 words): the legal terms as the law uses them (Versicherte, \
Invalidenrente, Arbeitsunfähigkeit, IV-Stelle, Ausgleichskasse). Base form, no articles, no pronouns: replace \
"diese", "sie", "die Person" with the term they stand for.
- Relation: a short German verb phrase (hat Anspruch auf, setzt voraus, wird berechnet nach, beträgt, endet mit, \
ist zuständig für, gilt für).
- Conditions, figures, periods and deadlines go into the object, briefly ("Invaliditätsgrad von mindestens 40 \
Prozent", "während eines Jahres"). A rule with several conditions gives one triple per condition.
- A cited article becomes an object such as "Art. 7 ATSG" (article number, act abbreviation; add "Abs. 2" only if \
cited). "dieses Gesetzes" means the act the passage belongs to.
- Definitions: (term, ist definiert als, short definition). Exceptions: (term, gilt nicht für, case).
- Leave out footnotes and amendment notes. A repealed passage ("Aufgehoben") gives no triples.
- Cover the whole passage; do not add knowledge that is not in it.

Answer with JSON only: {"triples": [["subject", "relation", "object"], ...]}

Example passage (Art. 1 EOG, Entschädigungsberechtigte Personen): "1 Personen, welche Dienst leisten in der \
schweizerischen Armee oder im Rotkreuzdienst, haben für jeden besoldeten Diensttag Anspruch auf eine Entschädigung."
Answer: {"triples": [["Dienstleistende in der Armee", "haben Anspruch auf", "Erwerbsausfallentschädigung"], \
["Dienstleistende im Rotkreuzdienst", "haben Anspruch auf", "Erwerbsausfallentschädigung"], \
["Erwerbsausfallentschädigung", "wird ausgerichtet für", "jeden besoldeten Diensttag"]]}"""
PROMPT_SHA = hashlib.sha256(PROMPT.encode()).hexdigest()[:12]


def units(acts: list[str] | None = None, skip: list[str] | None = None) -> list[dict]:
    """German Fedlex passages valid since SINCE, merged by act, reference and cleaned text."""
    law = sqlite3.connect(f"file:{LAW_DB}?mode=ro", uri=True)
    law.row_factory = sqlite3.Row
    out: dict[str, dict] = {}
    q = ("select pid, ref, sr, art, title, heading, valid_from, valid_to, text from passage "
         "where source = 'fedlex' and lang = 'de' and not toc and (valid_to is null or valid_to >= ?) order by pid")
    for r in law.execute(q, (SINCE,)):
        act = r["ref"].rsplit(" ", 1)[-1]
        if (acts and act not in acts) or (skip and act in skip):
            continue
        text = re.sub(r"\s+", " ", clean(r["text"])).strip()
        key = f"{r['ref']}|{hashlib.sha256(text.encode()).hexdigest()[:16]}"
        u = out.setdefault(key, {"key": key, "ref": r["ref"], "sr": r["sr"], "title": r["title"],
                                 "heading": r["heading"], "text": text, "pids": []})
        u["pids"].append([r["pid"], r["valid_from"], r["valid_to"]])
    return list(out.values())


def done() -> dict[str, dict]:
    if not OUT.exists():
        return {}
    have = {}
    for line in open(OUT):
        r = json.loads(line)
        have[r["key"]] = r  # a later line (retry) wins
    return have


def parse(text: str) -> list[list[str]]:
    data, _ = json.JSONDecoder().raw_decode(text[text.index("{"):])  # first JSON object; text after it is ignored
    triples = [[str(x).strip() for x in t] for t in data["triples"]]
    bad = [t for t in triples if len(t) != 3 or not all(t)]
    if bad:
        raise ValueError(f"malformed triples: {bad[:3]}")
    return triples


async def run(acts: list[str] | None, limit: int | None, workers: int, skip: list[str] | None = None):
    from inspect_ai.model import ChatMessageSystem, ChatMessageUser, get_model
    from bot import claude_code_model  # noqa: F401
    model = get_model(MODEL, effort="low")
    have = {k for k, r in done().items() if not r.get("error")}
    todo = [u for u in units(acts, skip) if u["key"] not in have][:limit]
    print(f"{len(todo)} units to extract ({len(have)} done), {workers} at a time", flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out = open(OUT, "a")
    sem, n, errors, t0 = asyncio.Semaphore(workers), 0, 0, time.time()

    async def one(u):
        nonlocal n, errors
        async with sem:
            head = f"{u['ref']}" + (f", {u['heading']}" if u["heading"] else "") + f" ({u['title']})"
            rec = {k: u[k] for k in ("key", "ref", "sr", "heading", "pids")}
            rec.update(model=MODEL, prompt_sha=PROMPT_SHA, chars=len(u["text"]))
            t1 = time.time()
            try:
                res = await model.generate([ChatMessageSystem(content=PROMPT),
                                            ChatMessageUser(content=f"Passage ({head}):\n{u['text']}")])
                rec["usage"] = {"input": res.usage.input_tokens, "output": res.usage.output_tokens,
                                "cache_write": res.usage.input_tokens_cache_write,
                                "cache_read": res.usage.input_tokens_cache_read, "cost": res.usage.total_cost}
                rec["triples"] = parse(res.completion)
            except Exception as e:  # noqa: BLE001  one failed unit must not stop the rest
                rec["error"] = repr(e)[:500]
                errors += 1
            rec["seconds"], rec["at"] = round(time.time() - t1, 1), time.strftime("%Y-%m-%dT%H:%M:%S")
            line = json.dumps(rec, ensure_ascii=False)
            assert json.loads(line)["key"] == u["key"]
            out.write(line + "\n")
            out.flush()
            n += 1
            if n % 25 == 0:
                print(f"  {n}/{len(todo)} ({time.time() - t0:.0f}s, {errors} errors)", flush=True)

    await asyncio.gather(*(one(u) for u in todo))
    out.close()
    print(f"done: {n} units in {time.time() - t0:.0f}s, {errors} errors")


def stats():
    have = done()
    ok = [r for r in have.values() if not r.get("error")]
    tr = [t for r in ok for t in r["triples"]]
    phrases = {p for t in tr for p in (t[0], t[2])}
    print(f"units {len(have)}, ok {len(ok)}, errors {len(have) - len(ok)}")
    print(f"triples {len(tr)} ({len(tr) / max(len(ok), 1):.1f} per unit, "
          f"{1000 * len(tr) / max(sum(r['chars'] for r in ok), 1):.1f} per 1000 chars), distinct phrases {len(phrases)}")
    if ok:
        for k in ("input", "cache_write", "cache_read", "output", "cost"):
            vals = [r["usage"].get(k) or 0 for r in ok]
            print(f"  {k}: mean {sum(vals) / len(vals):.4g}, total {sum(vals):.4g}")


def show(ref: str):
    for r in done().values():
        if r["ref"] == ref:
            print(r["key"], r["pids"], r.get("error", ""))
            for t in r.get("triples", []):
                print("  ", " | ".join(t))


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    opts = dict(zip(args[::2], args[1::2]))
    if cmd == "run":
        acts = opts.get("--acts", "ATSG,IVG")
        asyncio.run(run(None if acts == "all" else acts.split(","), int(opts["--limit"]) if "--limit" in opts else None,
                        int(opts.get("--workers", 20)), opts["--skip"].split(",") if "--skip" in opts else None))
    elif cmd == "stats":
        stats()
    elif cmd == "show":
        show(args[0])
