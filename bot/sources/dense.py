"""Dense search over the law corpus (phase 5): every passage of index/law.sqlite embedded, the question's nearest.

Embeddings: Qwen3-Embedding-8B via Nebius, as in phase 4 (bot/sources/concept_embed.py: same request, retries, query
instruction). Passages of one language (German for now), tables of contents left out (toc = 1, as in the full-text
index). Text embedded, without instruction: "ref, heading (title): text", cut at MAX_CHARS. Versions of an article
with the same text are embedded once (key = sha1 of the embedded text).

Files in index/dense/<lang>/ (derived, not versioned):
  parts/*.npz   finished batches (keys, vectors); a new start skips keys already done
  emb.npy       U x 4096 float16, one row per distinct text (normalized)
  keys.json     the U text keys in row order
  pid_row.json  passage pid -> row

Search (`Dense.search`): cosine of the question to every passage valid in the item's law period (law.period) and in
the given sources, one passage per reference (the best-scoring version). Brute force over a float32 matrix in memory.

Usage:
  uv run bot/sources/dense.py run [--lang de] [--limit N] [--workers 8]   # embed (resumable)
  uv run bot/sources/dense.py pack [--lang de]                           # parts -> emb.npy, keys.json, pid_row.json
  uv run bot/sources/dense.py search "<question>" [--as-of 2024] [--k 10] [--sources fedlex]
"""
import asyncio
import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from bot.sources.concept_embed import BATCH_CHARS, BATCH_ITEMS, DIMS, embed_queries, key, post  # noqa: E402
from bot.sources.law import DB, index as law_index, period  # noqa: E402

OUT = ROOT / "index" / "dense"
MAX_CHARS = 8000


def text_of(r) -> str:
    head = r["ref"] + (f", {r['heading']}" if r["heading"] else "") + (f" ({r['title']})" if r["title"] else "")
    return f"{head}: {r['text']}"[:MAX_CHARS]


def tkey(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


def passages(lang: str) -> tuple[dict[str, str], dict[str, str]]:
    """(text key -> text, pid -> text key) for all searchable passages of one language."""
    db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    texts, pid_key = {}, {}
    for r in db.execute("select pid, ref, heading, title, text from passage where lang = ? and not toc", (lang,)):
        t = text_of(r)
        k = tkey(t)
        texts[k] = t
        pid_key[r["pid"]] = k
    return texts, pid_key


def parts(d: Path) -> dict[str, np.ndarray]:
    have = {}
    for f in sorted((d / "parts").glob("*.npz")):
        z = np.load(f)
        have.update(zip(z["ids"].tolist(), z["vec"]))
    return have


def batches(items):
    b, chars = [], 0
    for it in items:
        if b and (len(b) >= BATCH_ITEMS or chars + len(it[1]) > BATCH_CHARS):
            yield b
            b, chars = [], 0
        b.append(it)
        chars += len(it[1])
    if b:
        yield b


async def run(lang: str, limit: int | None, workers: int):
    d = OUT / lang
    (d / "parts").mkdir(parents=True, exist_ok=True)
    texts, _ = passages(lang)
    have = set(parts(d))
    # longest first within the run would front-load failures; keep corpus order (sources, then documents)
    todo = [(k, t) for k, t in texts.items() if k not in have][:limit]
    bs = list(batches(todo))
    print(f"{lang}: {len(texts)} distinct texts, {len(todo)} to embed ({len(have)} done), {len(bs)} batches, "
          f"{sum(len(t) for _, t in todo) / 1e6:.1f}M chars", flush=True)
    headers = {"Authorization": f"Bearer {key()}"}
    sem, n, tokens, t0 = asyncio.Semaphore(workers), 0, 0, time.time()
    stamp = time.strftime("%Y%m%d%H%M%S")
    async with httpx.AsyncClient(headers=headers, timeout=180,
                                 limits=httpx.Limits(max_connections=workers)) as client:
        async def one(j, b):
            nonlocal n, tokens
            async with sem:
                vec, tok = await post(client, [t for _, t in b])
            np.savez(d / "parts" / f"{stamp}_{j:05d}.npz", ids=np.array([k for k, _ in b]),
                     vec=vec.astype(np.float16))
            n, tokens = n + 1, tokens + tok
            if n % 50 == 0 or n == len(bs):
                el = time.time() - t0
                print(f"  {n}/{len(bs)} batches, {tokens / 1e6:.2f}M tokens, {el:.0f}s, "
                      f"eta {el / n * (len(bs) - n) / 60:.0f} min", flush=True)

        await asyncio.gather(*(one(j, b) for j, b in enumerate(bs)))
    print(f"{lang}: done, {tokens / 1e6:.2f}M tokens", flush=True)


def pack(lang: str):
    d = OUT / lang
    texts, pid_key = passages(lang)
    have = parts(d)
    missing = [k for k in texts if k not in have]
    if missing:
        sys.exit(f"{len(missing)} of {len(texts)} texts not embedded yet, not packed")
    keys = list(texts)
    mat = np.stack([have[k] for k in keys])
    assert mat.shape == (len(keys), DIMS) and np.isfinite(mat.astype(np.float32)).all()
    row = {k: i for i, k in enumerate(keys)}
    pid_row = {pid: row[k] for pid, k in pid_key.items()}
    assert len(pid_row) == len(pid_key) and max(pid_row.values()) == len(keys) - 1
    np.save(d / "emb.npy", mat)
    (d / "keys.json").write_text(json.dumps(keys))
    (d / "pid_row.json").write_text(json.dumps(pid_row))
    print(f"{lang}: {mat.shape}, {mat.nbytes / 1e9:.2f} GB, {len(pid_row)} passages")


class Dense:
    def __init__(self, lang: str = "de"):
        d = OUT / lang
        self.lang = lang
        self.mat = np.load(d / "emb.npy").astype(np.float32)
        pid_row = json.loads((d / "pid_row.json").read_text())
        db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
        meta = {r[0]: r[1:] for r in db.execute(
            "select pid, source, ref, valid_from, valid_to from passage where lang = ? and not toc", (lang,))}
        self.pids = list(pid_row)
        self.row = np.array([pid_row[p] for p in self.pids])
        self.source = np.array([meta[p][0] for p in self.pids])
        self.ref = [meta[p][1] for p in self.pids]
        self.vf = np.array([meta[p][2] or "0000" for p in self.pids])
        self.vt = np.array([meta[p][3] or "9999" for p in self.pids])

    def scores(self, qvecs: np.ndarray) -> np.ndarray:
        """Q x passages cosine (rows of qvecs normalized)."""
        return (qvecs.astype(np.float32) @ self.mat.T)[:, self.row]

    def ranked(self, score: np.ndarray, as_of: str | None, k: int, sources: list[str] | None = None) -> list[str]:
        """pids of the k best passages valid in the period, one per reference."""
        ok = np.ones(len(self.pids), bool)
        if as_of:
            p = period(as_of)
            ok &= (self.vf <= p["d2"]) & (self.vt >= p["d1"])
        if sources:
            ok &= np.isin(self.source, sources)
        s = np.where(ok, score, -np.inf)
        top = np.argpartition(-s, min(len(s) - 1, 20 * k))[:20 * k]
        out, refs = [], set()
        for j in top[np.argsort(-s[top])]:
            if not np.isfinite(s[j]):
                break
            if self.ref[j] not in refs:
                refs.add(self.ref[j])
                out.append(self.pids[j])
                if len(out) == k:
                    break
        return out

    def search(self, qvec: np.ndarray, as_of: str | None, k: int = 20, sources: list[str] | None = None) -> list[dict]:
        """Passages (rows of law.sqlite, with 'score') for one normalized question vector."""
        score = self.scores(qvec[None])[0]
        pids = self.ranked(score, as_of, k, sources)
        by_pid = {pid: i for i, pid in enumerate(self.pids)}
        rows = law_index().by_pids(pids)
        for r in rows:
            r["score"] = float(score[by_pid[r["pid"]]])
        return rows


OTHER = ["bsv_vollzug", "oak_bv", "ahv_iv_merkblaetter"]
_HEAD = ("Passages from Swiss federal law (acts and ordinances, Fedlex) and federal practice (BSV directives, OAK BV, "
         "AHV/IV leaflets), found by {how} for this question, in the version in force in {{as_of}}. Use them where they "
         "apply and cite them by their reference. The search can miss the decisive rule and can return unrelated "
         "passages: rely on your own knowledge where they do not cover a point.")
HEADER_DENSE = _HEAD.format(how="a semantic search (similarity of meaning)")
HEADER_HYBRID = _HEAD.format(how="a full-text search and a semantic search (similarity of meaning) together")
# phase 6 step 5: the same passages, but the answer from them alone (how much comes from the model's memory)
HEADER_ONLY = ("Passages from Swiss federal law (acts and ordinances, Fedlex) and federal practice (BSV directives, OAK BV, "
               "AHV/IV leaflets), found by a semantic search (similarity of meaning) for this question, in the version in "
               "force in {as_of}. Answer only from these passages and cite them by their reference. Do not use your own "
               "knowledge of the law, its figures or practice: where the passages do not cover a point, say so in the "
               "answer (\"nicht in den Quellen gefunden\") instead of answering that point.")


def dense_retrieve(qvec: np.ndarray, lang: str, as_of: str, k_fedlex: int, k_other: int) -> tuple[list[dict], dict]:
    """Phase 5 dense RAG: the k_fedlex nearest Fedlex articles and the k_other nearest directive / OAK / leaflet
    passages, valid in the law period, one per reference."""
    dx = index(lang)
    fed = dx.search(qvec, as_of, k_fedlex, ["fedlex"])
    other = dx.search(qvec, as_of, k_other, OTHER) if k_other else []
    return fed + other, {"scores": [round(p["score"], 4) for p in fed + other]}


def hybrid_retrieve(qvec: np.ndarray, question: str, lang: str, as_of: str, plan: dict, k_fedlex: int, k_other: int,
                    near: int = 2, w_dense: float = 2.0, per_list: int = 30) -> tuple[list[dict], dict]:
    """Phase 5 hybrid RAG: the BM25 lists of haiku-law-rag (question, plan terms, named articles + neighbours within
    `near`; for the other sources without named articles) and the dense list (per_list deep, weight w_dense), merged
    by RRF; k_fedlex Fedlex articles and k_other directive / OAK / leaflet passages."""
    from bot.sources import law_query
    dx = index(lang)
    fl = law_query.gather(question, lang, as_of, plan, per_list, ["fedlex"], near)
    fl["dense"] = dx.search(qvec, as_of, per_list, ["fedlex"])
    fed = law_query.fuse(fl, k_fedlex, {"dense": w_dense})
    ol = {}
    if k_other:
        ol = law_query.gather(question, lang, as_of, {**plan, "articles": []}, per_list, OTHER)
        ol["dense"] = dx.search(qvec, as_of, per_list, OTHER)
    other = law_query.fuse(ol, k_other, {"dense": w_dense}) if k_other else []
    lists = {f"fedlex_{n}": [p["ref"] for p in r] for n, r in fl.items()}
    lists.update({f"other_{n}": [p["ref"] for p in r] for n, r in ol.items()})
    return fed + other, {"lists": lists}


_INDEX: dict[str, Dense] = {}


def index(lang: str = "de") -> Dense:
    if lang not in _INDEX:
        _INDEX[lang] = Dense(lang)
    return _INDEX[lang]


if __name__ == "__main__":
    args, opts = [], {}
    it = iter(sys.argv[1:])
    for a in it:
        if a.startswith("--"):
            opts[a[2:].replace("-", "_")] = next(it)
        else:
            args.append(a)
    lang = opts.get("lang", "de")
    if args[0] == "run":
        asyncio.run(run(lang, int(opts["limit"]) if "limit" in opts else None, int(opts.get("workers", 8))))
    elif args[0] == "pack":
        pack(lang)
    elif args[0] == "search":
        t = time.time()
        rows = index(lang).search(embed_queries([args[1]])[0], opts.get("as_of"), int(opts.get("k", 10)),
                                  opts["sources"].split(",") if "sources" in opts else None)
        for r in rows:
            print(f"--- {r['score']:.3f} {r['ref']} [{r['valid_from']} – {r['valid_to']}] {r['heading'] or ''}")
            print("   ", r["text"][:300].replace("\n", " "))
        print(f"\n{len(rows)} passages, {time.time() - t:.2f}s")
    else:
        sys.exit(__doc__)
