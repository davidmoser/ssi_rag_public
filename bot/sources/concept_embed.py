"""Concept graph (phase 4 step 2), stage 2: embeddings of passages, triples and phrases, as in HippoRAG 2.

Qwen3-Embedding-8B via the Nebius Token Factory API (OpenAI-compatible; key NEBIUS_API_KEY in .env). Documents are
embedded without instruction; questions get the Qwen query instruction at query time (`embed_queries`).
Full 4096 dimensions, normalized, stored as float16; a shorter vector is its prefix, renormalized (Matryoshka).

Texts (from index/concept/triples.jsonl, units without error):
  passage  one per unit: "Art. 28 IVG, heading (title): text", id = unit key
  triple   one per distinct triple: "subject relation object"
  phrase   one per distinct subject or object

Output index/concept/emb/<kind>.npy (N x 4096 float16) and <kind>.json (ids in row order). Resumable: finished
batches go to index/concept/emb/parts/<kind>/*.npz and are skipped on the next start; `pack` builds the final files.

Usage:
  uv run bot/sources/concept_embed.py run [--kinds passage,triple,phrase] [--limit N] [--workers 8]
  uv run bot/sources/concept_embed.py pack
  uv run bot/sources/concept_embed.py near "IV-Rente" [--kind phrase] [--k 10]
"""
import asyncio
import json
import sys
import time
from pathlib import Path

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from bot.sources.concept_extract import done, units  # noqa: E402

EMB = ROOT / "index" / "concept" / "emb"
URL = "https://api.tokenfactory.nebius.com/v1/embeddings"
MODEL = "Qwen/Qwen3-Embedding-8B"
DIMS = 4096
KINDS = ("passage", "triple", "phrase")
QUERY_INSTRUCT = "Given a question on Swiss social insurance law, retrieve the legal statements that answer it"
BATCH_ITEMS, BATCH_CHARS = 128, 40_000


def key() -> str:
    for line in open(ROOT / ".env"):
        if line.startswith("NEBIUS_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"')
    raise SystemExit("NEBIUS_API_KEY missing in .env")


def triple_text(t) -> str:
    return " ".join(t)


def texts(kind: str) -> dict[str, str]:
    """id -> text to embed, for one kind."""
    ok = [r for r in done().values() if not r.get("error")]
    if kind == "passage":
        us = {u["key"]: u for u in units()}
        out = {}
        for r in ok:
            u = us[r["key"]]
            head = u["ref"] + (f", {u['heading']}" if u["heading"] else "") + f" ({u['title']})"
            out[r["key"]] = f"{head}: {u['text']}"
        return out
    trip = sorted({tuple(t) for r in ok for t in r["triples"]})
    if kind == "triple":
        return {triple_text(t): triple_text(t) for t in trip}
    return {p: p for p in sorted({p for t in trip for p in (t[0], t[2])})}


def batches(items: list[tuple[str, str]]):
    b, chars = [], 0
    for it in items:
        if b and (len(b) >= BATCH_ITEMS or chars + len(it[1]) > BATCH_CHARS):
            yield b
            b, chars = [], 0
        b.append(it)
        chars += len(it[1])
    if b:
        yield b


async def post(client: httpx.AsyncClient, inputs: list[str]) -> tuple[np.ndarray, int]:
    for attempt in range(8):
        try:
            r = await client.post(URL, json={"model": MODEL, "input": inputs})
            if r.status_code == 200:
                data = r.json()
                vec = np.array([d["embedding"] for d in sorted(data["data"], key=lambda d: d["index"])],
                               dtype=np.float32)
                if vec.shape != (len(inputs), DIMS):
                    raise ValueError(f"shape {vec.shape} for {len(inputs)} inputs")
                return vec / np.linalg.norm(vec, axis=1, keepdims=True), data["usage"]["prompt_tokens"]
            if r.status_code not in (429, 500, 502, 503, 504):
                raise RuntimeError(f"{r.status_code}: {r.text[:300]}")
        except (httpx.TransportError, ValueError) as e:
            print(f"  retry {attempt}: {e!r}"[:200], flush=True)
        await asyncio.sleep(2 ** attempt)
    raise RuntimeError("embedding request failed 8 times")


def parts(kind: str) -> dict[str, np.ndarray]:
    have = {}
    for f in sorted((EMB / "parts" / kind).glob("*.npz")):
        z = np.load(f)
        have.update(zip(z["ids"].tolist(), z["vec"]))
    return have


async def run(kinds, limit, workers):
    headers = {"Authorization": f"Bearer {key()}"}
    async with httpx.AsyncClient(headers=headers, timeout=180,
                                 limits=httpx.Limits(max_connections=workers)) as client:
        for kind in kinds:
            have = set(parts(kind))
            todo = [(i, t) for i, t in texts(kind).items() if i not in have][:limit]
            bs = list(batches(todo))
            print(f"{kind}: {len(todo)} to embed ({len(have)} done), {len(bs)} batches, "
                  f"{sum(len(t) for _, t in todo) / 1e6:.1f}M chars", flush=True)
            d = EMB / "parts" / kind
            d.mkdir(parents=True, exist_ok=True)
            sem, n, tokens, t0 = asyncio.Semaphore(workers), 0, 0, time.time()
            stamp = time.strftime("%Y%m%d%H%M%S")

            async def one(j, b):
                nonlocal n, tokens
                async with sem:
                    vec, tok = await post(client, [t for _, t in b])
                np.savez(d / f"{stamp}_{j:05d}.npz", ids=np.array([i for i, _ in b]), vec=vec.astype(np.float16))
                n, tokens = n + 1, tokens + tok
                if n % 50 == 0 or n == len(bs):
                    print(f"  {n}/{len(bs)} batches, {tokens / 1e6:.2f}M tokens, {time.time() - t0:.0f}s", flush=True)

            await asyncio.gather(*(one(j, b) for j, b in enumerate(bs)))
            print(f"{kind}: done, {tokens / 1e6:.2f}M tokens", flush=True)


def pack():
    for kind in KINDS:
        want, have = texts(kind), parts(kind)
        missing = [i for i in want if i not in have]
        if missing:
            print(f"{kind}: {len(missing)} of {len(want)} missing, not packed")
            continue
        ids = list(want)
        mat = np.stack([have[i] for i in ids])
        assert mat.shape == (len(ids), DIMS) and np.isfinite(mat.astype(np.float32)).all()
        np.save(EMB / f"{kind}.npy", mat)
        (EMB / f"{kind}.json").write_text(json.dumps(ids, ensure_ascii=False))
        print(f"{kind}: {mat.shape}, {mat.nbytes / 1e9:.2f} GB")


def load(kind: str, dims: int = DIMS) -> tuple[list[str], np.ndarray]:
    ids = json.loads((EMB / f"{kind}.json").read_text())
    mat = np.load(EMB / f"{kind}.npy", mmap_mode="r")[:, :dims].astype(np.float32)
    return ids, mat / np.linalg.norm(mat, axis=1, keepdims=True)


def embed_queries(qs: list[str], dims: int = DIMS) -> np.ndarray:
    """Questions with the Qwen query instruction, synchronous. Network errors and 429/5xx are retried with backoff
    (about 4 minutes in all): one failed request stopped a whole benchmark run (2026-11-18, "No route to host")."""
    body = {"model": MODEL, "input": [f"Instruct: {QUERY_INSTRUCT}\nQuery: {q}" for q in qs]}
    for attempt in range(8):
        try:
            r = httpx.post(URL, headers={"Authorization": f"Bearer {key()}"}, timeout=120, json=body)
            if r.status_code not in (429, 500, 502, 503, 504):
                break
        except httpx.TransportError:
            if attempt == 7:
                raise
        time.sleep(2 ** attempt)
    r.raise_for_status()
    vec = np.array([d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])],
                   dtype=np.float32)[:, :dims]
    return vec / np.linalg.norm(vec, axis=1, keepdims=True)


def near(text: str, kind: str, k: int):
    ids, mat = load(kind)
    r = httpx.post(URL, headers={"Authorization": f"Bearer {key()}"}, timeout=120,
                   json={"model": MODEL, "input": [text]})
    v = np.array(r.json()["data"][0]["embedding"], dtype=np.float32)
    s = mat @ (v / np.linalg.norm(v))
    for j in np.argsort(-s)[:k]:
        print(f"  {s[j]:.3f}  {ids[j][:120]}")


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    opts = dict(zip(args[::2], args[1::2])) if cmd != "near" else dict(zip(args[1::2], args[2::2]))
    if cmd == "run":
        asyncio.run(run(opts.get("--kinds", ",".join(KINDS)).split(","),
                        int(opts["--limit"]) if "--limit" in opts else None, int(opts.get("--workers", 8))))
    elif cmd == "pack":
        pack()
    elif cmd == "near":
        near(args[0], opts.get("--kind", "phrase"), int(opts.get("--k", 10)))
