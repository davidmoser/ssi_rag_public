"""Phase 5 step 5: rerank the hybrid search's candidates, measured on the recall set of law_search.py (development
items only, no answer model). Does a reranker bring the hybrid's 20 Fedlex articles closer to what its larger
candidate list holds?

Candidates per item: the top N Fedlex articles of the hybrid search of haiku-hybrid-rag (BM25 lists with the cached
Haiku plan + dense list weighted 2, RRF), cached in rerank_search/candidates.jsonl. Rerankers, local on the CPU
(dependency group `rerank`), scores cached per model in rerank_search/scores_<model>.jsonl (resumable):
  bge        BAAI/bge-reranker-v2-m3 (cross-encoder, multilingual)
  qwen06     Qwen/Qwen3-Reranker-0.6B (yes/no probability, with an instruction)
Query: the item text (context, question, options); passage: "ref, heading (title): text" cut at PASSAGE_CHARS.
Listwise LLM rerankers (one call per item: the question and all candidates, cut at rerank.CHARS, numbered; the reply
names the rerank.TOP most useful in order; candidates not named follow in hybrid order), cached in
rerank_search/llm_<name>.jsonl (reply, usage; resumable):
  haiku      claudecode/haiku, low effort (subscription)
  qwen235    Qwen/Qwen3-235B-A22B-Instruct-2507 via Nebius (paid), temperature 0

Variants (k articles): hybrid@k (no reranker), <model>@k (reranker order), <model>+rrf@k (RRF of hybrid rank and
reranker rank).

Usage:
  uv run --group rerank benchmark/analysis/rerank_search.py candidates [--n 50]
  uv run --group rerank benchmark/analysis/rerank_search.py score <model> [--limit N] [--batch 8]
  uv run benchmark/analysis/rerank_search.py llm <haiku|qwen235> [--limit N] [--workers 10]
  uv run --group rerank benchmark/analysis/rerank_search.py measure
"""
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from concept_search import qvecs  # noqa: E402
from law_search import dev_items, found, load_plans  # noqa: E402

from bot.sources import dense, law_query, rerank  # noqa: E402
from bot.sources.rerank import parse_ranking  # noqa: E402
from bot.sources.law import index as law_index  # noqa: E402

OUT = Path(__file__).resolve().parent / "rerank_search"
CANDS = OUT / "candidates.jsonl"
PASSAGE_CHARS = 2000
MAX_TOKENS = 1024
MODELS = {"bge": "BAAI/bge-reranker-v2-m3", "qwen06": "Qwen/Qwen3-Reranker-0.6B"}
INSTRUCT = "Given a question on Swiss social insurance law, judge whether the legal passage helps to answer it"
KS = (10, 20, 30)
LLMS = {"haiku": "claudecode/haiku", "qwen235": "Qwen/Qwen3-235B-A22B-Instruct-2507"}
NEBIUS_CHAT = "https://api.tokenfactory.nebius.com/v1/chat/completions"
def candidates(n: int):
    law, plans, qv, dx = law_index(), load_plans(), qvecs(), dense.index("de")
    items = [i for i in dev_items() if i["id"] in plans and i["id"] in qv]
    out = []
    for j, it in enumerate(items, 1):
        if j % 100 == 0:
            print(f"  {j}/{len(items)}", flush=True)
        year = str(it["as_of"])
        gl = [tuple(x) for x in it["gold"] if law.article(x[0], x[1], "de", year)]
        if not gl:
            continue
        text = law_query.item_text(it)
        found_, _ = dense.hybrid_retrieve(qv[it["id"]], text, "de", year, plans[it["id"]]["plan"], n, 0)
        out.append({"id": it["id"], "query": text, "gold": [list(x) for x in gl],
                    "cands": [{"pid": p["pid"], "ref": p["ref"], "sr": p["sr"], "art": p["art"], "source": p["source"],
                               "text": dense.text_of(p)[:PASSAGE_CHARS]} for p in found_]})
    lines = [json.dumps(r, ensure_ascii=False) for r in out]
    assert all(json.loads(x)["cands"] for x in lines)
    OUT.mkdir(exist_ok=True)
    CANDS.write_text("\n".join(lines) + "\n")
    print(f"{len(out)} items, {n} candidates each -> {CANDS.relative_to(ROOT)}")


def load_cands() -> list[dict]:
    return [json.loads(line) for line in open(CANDS)]


def scorer(name: str):
    import torch
    from transformers import AutoModelForCausalLM, AutoModelForSequenceClassification, AutoTokenizer
    torch.set_grad_enabled(False)
    path = MODELS[name]
    if name == "bge":
        tok = AutoTokenizer.from_pretrained(path)
        model = AutoModelForSequenceClassification.from_pretrained(path).eval()

        def score(query, docs):
            enc = tok([[query, d] for d in docs], padding=True, truncation=True, max_length=MAX_TOKENS,
                      return_tensors="pt")
            return model(**enc).logits.view(-1).float().tolist()
        return score
    tok = AutoTokenizer.from_pretrained(path, padding_side="left")
    model = AutoModelForCausalLM.from_pretrained(path).eval()
    yes, no = tok.convert_tokens_to_ids("yes"), tok.convert_tokens_to_ids("no")
    prefix = ("<|im_start|>system\nJudge whether the Document meets the requirements based on the Query and the "
              "Instruct provided. Note that the answer can only be \"yes\" or \"no\".<|im_end|>\n<|im_start|>user\n")
    suffix = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
    pre, suf = tok.encode(prefix, add_special_tokens=False), tok.encode(suffix, add_special_tokens=False)

    def score(query, docs):
        body = [f"<Instruct>: {INSTRUCT}\n<Query>: {query}\n<Document>: {d}" for d in docs]
        enc = tok(body, padding=False, truncation=True, max_length=MAX_TOKENS - len(pre) - len(suf),
                  add_special_tokens=False)
        ids = [pre + x + suf for x in enc["input_ids"]]
        enc = tok.pad({"input_ids": ids}, padding=True, return_tensors="pt")
        logits = model(**enc).logits[:, -1, :]
        pair = torch.stack([logits[:, no], logits[:, yes]], dim=1).float()
        return torch.log_softmax(pair, dim=1)[:, 1].exp().tolist()
    return score


def score(name: str, limit: int | None, batch: int):
    path = OUT / f"scores_{name}.jsonl"
    have = {json.loads(line)["id"] for line in open(path)} if path.exists() else set()
    todo = [r for r in load_cands() if r["id"] not in have][:limit]
    print(f"{name}: {len(todo)} items to score ({len(have)} done)", flush=True)
    fn, t0 = scorer(name), time.time()
    with open(path, "a") as out:
        for j, r in enumerate(todo, 1):
            docs = [c["text"] for c in r["cands"]]
            s = []
            for a in range(0, len(docs), batch):
                s += fn(r["query"], docs[a:a + batch])
            line = json.dumps({"id": r["id"], "model": MODELS[name], "scores": [round(x, 5) for x in s]})
            assert len(json.loads(line)["scores"]) == len(docs)
            out.write(line + "\n")
            out.flush()
            if j % 10 == 0 or j == len(todo):
                el = time.time() - t0
                print(f"  {j}/{len(todo)}, {el / j:.1f}s per item, eta {el / j * (len(todo) - j) / 60:.0f} min",
                      flush=True)


def rerank_prompt(r: dict) -> str:
    return rerank.prompt(r["query"], [c["text"] for c in r["cands"]])


async def call_haiku(model, prompt):
    reply = await model.generate(prompt)
    u = reply.usage
    return reply.completion, ({"input": u.input_tokens + (u.input_tokens_cache_read or 0) + (u.input_tokens_cache_write or 0),
                               "output": u.output_tokens} if u else {})


async def call_nebius(client, prompt):
    import asyncio
    import httpx
    body = {"model": LLMS["qwen235"], "temperature": 0, "max_tokens": 1000,
            "messages": [{"role": "user", "content": prompt}]}
    for attempt in range(8):
        try:
            r = await client.post(NEBIUS_CHAT, json=body)
            if r.status_code == 200:
                d = r.json()
                return d["choices"][0]["message"]["content"], {"input": d["usage"]["prompt_tokens"],
                                                               "output": d["usage"]["completion_tokens"]}
            if r.status_code not in (429, 500, 502, 503, 504):
                raise RuntimeError(f"{r.status_code}: {r.text[:300]}")
        except httpx.TransportError as e:
            print(f"  retry {attempt}: {e!r}"[:200], flush=True)
        await asyncio.sleep(2 ** attempt)
    raise RuntimeError("Nebius request failed 8 times")


async def llm(name: str, limit: int | None, workers: int):
    import asyncio
    import httpx
    path = OUT / f"llm_{name}.jsonl"
    have = {json.loads(line)["id"] for line in open(path) if not json.loads(line).get("error")} if path.exists() else set()
    todo = [r for r in load_cands() if r["id"] not in have][:limit]
    print(f"{name}: {len(todo)} items to rank ({len(have)} done), {workers} at a time", flush=True)
    if name == "haiku":
        from inspect_ai.model import get_model
        from bot import claude_code_model  # noqa: F401
        model = get_model(LLMS[name], effort="low")
        call = lambda p: call_haiku(model, p)  # noqa: E731
        client = None
    else:
        from bot.sources.concept_embed import key
        client = httpx.AsyncClient(headers={"Authorization": f"Bearer {key()}"}, timeout=300)
        call = lambda p: call_nebius(client, p)  # noqa: E731
    sem, n, errors, tok, t0 = asyncio.Semaphore(workers), 0, 0, Counter(), time.time()
    out = open(path, "a")

    async def one(r):
        nonlocal n, errors
        rec = {"id": r["id"], "model": LLMS[name]}
        async with sem:
            try:
                text, usage = await call(rerank_prompt(r))
                rec.update(reply=text, usage=usage, ranking=parse_ranking(text, len(r["cands"])))
                tok.update(usage)
            except Exception as e:  # noqa: BLE001  one failed call must not stop the rest; retried on the next start
                rec["error"] = repr(e)[:500]
                errors += 1
        line = json.dumps(rec, ensure_ascii=False)
        assert json.loads(line)["id"] == r["id"]
        out.write(line + "\n")
        out.flush()
        n += 1
        if n % 25 == 0 or n == len(todo):
            print(f"  {n}/{len(todo)}, {errors} errors, tokens in {tok['input']:,} out {tok['output']:,}, "
                  f"{time.time() - t0:.0f}s", flush=True)

    await asyncio.gather(*(one(r) for r in todo))
    out.close()
    if client:
        await client.aclose()
    print(f"{name}: done; tokens in {tok['input']:,} out {tok['output']:,}; errors {errors}")


def load_llm(name: str) -> dict[str, list[int]]:
    path = OUT / f"llm_{name}.jsonl"
    out = {}
    if path.exists():
        for line in open(path):
            r = json.loads(line)
            if not r.get("error"):
                out[r["id"]] = r["ranking"]
    return out


def measure():
    cands = load_cands()
    n = len(cands[0]["cands"])
    scores = {}
    for name in MODELS:
        path = OUT / f"scores_{name}.jsonl"
        if path.exists():
            scores[name] = {json.loads(line)["id"]: json.loads(line)["scores"] for line in open(path)}
    llms = {m: load_llm(m) for m in LLMS if (OUT / f"llm_{m}.jsonl").exists()}
    ids = [r["id"] for r in cands if all(r["id"] in s for s in [*scores.values(), *llms.values()])]
    rows = {r["id"]: r for r in cands}
    variants = [f"hybrid@{k}" for k in (*KS, n)] + [f"{m}{x}@{k}" for m in [*scores, *llms] for x in ("", "+rrf")
                                                    for k in KS]
    hits, all_hits = Counter(), Counter()
    n_gold = 0
    for i in ids:
        r = rows[i]
        gl = [tuple(x) for x in r["gold"]]
        n_gold += len(gl)
        orders = {"hybrid": list(range(len(r["cands"])))}
        for m, s in scores.items():
            rr = sorted(range(len(s[i])), key=lambda j: -s[i][j])
            orders[m] = rr
            rank = {j: q for q, j in enumerate(rr)}
            orders[m + "+rrf"] = sorted(range(len(s[i])), key=lambda j: -(1 / (61 + j) + 1 / (61 + rank[j])))
        for m, lr in llms.items():
            rr = lr[i] + [j for j in range(len(r["cands"])) if j not in lr[i]]
            orders[m] = rr
            rank = {j: q for q, j in enumerate(rr)}
            orders[m + "+rrf"] = sorted(range(len(rr)), key=lambda j: -(1 / (61 + j) + 1 / (61 + rank[j])))
        for v in variants:
            name, k = v.rsplit("@", 1)
            fd = found([r["cands"][j] for j in orders[name][:int(k)]], gl)
            hits[v] += len(fd)
            all_hits[v] += len(fd) == len(gl)
    lines = [f"# Reranking the hybrid search ({len(ids)} development items citing an article)", "",
             f"Gold: {n_gold} cited articles. Candidates: the hybrid search's top {n} Fedlex articles "
             f"(haiku-hybrid-rag's search); rerankers on the CPU, passages cut at {PASSAGE_CHARS} characters, "
             f"{MAX_TOKENS} tokens per pair. hybrid@{n} = all candidates (the ceiling).", "",
             "| Variant | Articles found | Recall | Items with all found |", "|---|---|---|---|"]
    for v in variants:
        lines.append(f"| {v} | {hits[v]} | {hits[v] / n_gold:.1%} | {all_hits[v]} of {len(ids)} "
                     f"({all_hits[v] / len(ids):.0%}) |")
    (OUT / "results.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    args = sys.argv[1:]
    opt = lambda o, d: int(args[args.index(o) + 1]) if o in args else d  # noqa: E731
    if args[:1] == ["candidates"]:
        candidates(opt("--n", 50))
    elif args[:1] == ["score"]:
        score(args[1], opt("--limit", None), opt("--batch", 8))
    elif args[:1] == ["llm"]:
        import asyncio
        asyncio.run(llm(args[1], opt("--limit", None), opt("--workers", 10)))
    elif args[:1] == ["measure"]:
        measure()
    else:
        sys.exit(__doc__)
