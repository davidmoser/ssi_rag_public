"""Concept graph (phase 4 step 2), stage 3: the graph, as in HippoRAG 2. No model calls (Nebius only for the
abbreviation variant).

Nodes: phrases (row order of index/concept/emb/phrase.json), then passages (units of triples.jsonl).
Edges, all undirected:
  relation  subject - object of each triple, weight = number of distinct triples linking the pair
  context   passage - each phrase of its triples
  synonym   phrase - its nearest phrases by embedding: top K_NN down to MIN_SIM stored with their similarity, the
            threshold is chosen at query time. Phrases that are only an article reference ("Art. 7 Abs. 2 ATSG") get
            no synonym edges: Art. 28 IVG and Art. 29 IVG embed close but are different things.
Two synonym tables: `syn` from the phrases as written, `syn_abbr` from the phrases with abbreviations written out
("IV-Rente (IV = Invalidenversicherung)"; list in concept_abbrev.yaml plus act titles). The changed phrases are
embedded once and cached in index/concept/emb/phrase_abbr.npz.

Output: index/concept/graph.npz (arrays) and graph.json (phrases, units with validity, triples).

Usage:
  uv run bot/sources/concept_graph.py build
  uv run bot/sources/concept_graph.py check      # counts, hubs, neighbours of a few test phrases
"""
import asyncio
import json
import re
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path

import httpx
import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from bot.sources.concept_embed import EMB, batches, key, load, post, triple_text  # noqa: E402
from bot.sources.concept_extract import done, units  # noqa: E402
from bot.sources.law import DB as LAW_DB  # noqa: E402
from collectors.citations import CITATION  # noqa: E402

OUT = ROOT / "index" / "concept"
ABBR = Path(__file__).with_name("concept_abbrev.yaml")
ABBR_EMB = EMB / "phrase_abbr.npz"
K_NN, MIN_SIM, BLOCK = 50, 0.75, 1024
TEST = ["IV-Rente", "Invalidenrente", "Hilflosenentschädigung", "Ergänzungsleistungen", "Versicherte",
        "Art. 28 IVG", "Ausgleichskasse"]


def is_citation(p: str) -> bool:
    m = CITATION.match(p)
    return bool(m and m.end() == len(p))


def abbreviations() -> dict[str, str]:
    """Abbreviation -> written out: hand list plus German act abbreviations with their short title."""
    out = {}
    law = sqlite3.connect(f"file:{LAW_DB}?mode=ro", uri=True)
    for ref, title in law.execute("select ref, title from passage where source = 'fedlex' and lang = 'de' group by sr"):
        t = re.sub(r"\s*\([^)]*\)\s*$", "", title)                      # trailing "(IVG)"
        t = re.sub(r" vom \d{1,2}\.? \w+ \d{4}", "", t).strip()          # "vom 19. Juni 1959"
        out[ref.rsplit(" ", 1)[-1]] = t
    out.update(yaml.safe_load(ABBR.read_text()))
    return out


def expand(p: str, abbr: dict[str, str], pat: re.Pattern) -> str | None:
    found = list(dict.fromkeys(pat.findall(p)))
    return f"{p} ({'; '.join(f'{a} = {abbr[a]}' for a in found)})" if found else None


def abbr_embeddings(phrases: list[str]) -> dict[int, np.ndarray]:
    """Row -> embedding of the phrase with abbreviations written out, for phrases that have one."""
    abbr = abbreviations()
    pat = re.compile(r"(?<![\w])(" + "|".join(sorted(map(re.escape, abbr), key=len, reverse=True)) + r")(?![\w])")
    want = {i: e for i, p in enumerate(phrases) if not is_citation(p) and (e := expand(p, abbr, pat))}
    have = {}
    if ABBR_EMB.exists():
        z = np.load(ABBR_EMB)
        have = dict(zip(z["texts"].tolist(), z["vec"]))
    todo = sorted({e for e in want.values() if e not in have})
    print(f"abbreviation variant: {len(want)} phrases changed, {len(todo)} to embed", flush=True)
    if todo:
        async def go():
            async with httpx.AsyncClient(headers={"Authorization": f"Bearer {key()}"}, timeout=180,
                                         limits=httpx.Limits(max_connections=8)) as client:
                sem = asyncio.Semaphore(8)

                async def one(b):
                    async with sem:
                        vec, _ = await post(client, [t for _, t in b])
                    have.update(zip([t for _, t in b], vec.astype(np.float16)))
                await asyncio.gather(*(one(b) for b in batches([(t, t) for t in todo])))
        asyncio.run(go())
        texts = sorted(have)
        np.savez(ABBR_EMB, texts=np.array(texts), vec=np.stack([have[t] for t in texts]))
    return {i: have[e] for i, e in want.items()}


def knn(mat: np.ndarray, skip: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Top K_NN neighbours per row with similarity >= MIN_SIM (-1 / 0 where fewer); rows in `skip` neither have
    nor are neighbours."""
    n = len(mat)
    idx, sim = np.full((n, K_NN), -1, np.int32), np.zeros((n, K_NN), np.float16)
    t0 = time.time()
    for a in range(0, n, BLOCK):
        s = mat[a:a + BLOCK] @ mat.T
        s[:, skip] = -1
        s[np.arange(len(s)), np.arange(a, a + len(s))] = -1          # self
        top = np.argpartition(-s, K_NN, axis=1)[:, :K_NN]
        ts = np.take_along_axis(s, top, 1)
        order = np.argsort(-ts, axis=1)
        top, ts = np.take_along_axis(top, order, 1), np.take_along_axis(ts, order, 1)
        keep = ts >= MIN_SIM
        idx[a:a + BLOCK] = np.where(keep, top, -1)
        sim[a:a + BLOCK] = np.where(keep, ts, 0)
        if (a // BLOCK) % 20 == 0:
            print(f"  knn {a}/{n} ({time.time() - t0:.0f}s)", flush=True)
    idx[skip], sim[skip] = -1, 0
    return idx, sim


def build():
    t0 = time.time()
    phrases, pmat = load("phrase")
    pix = {p: i for i, p in enumerate(phrases)}
    trow = {t: i for i, t in enumerate(json.loads((EMB / "triple.json").read_text()))}
    prow = {k: i for i, k in enumerate(json.loads((EMB / "passage.json").read_text()))}
    ok = [r for r in done().values() if not r.get("error")]
    allu = {u["key"]: u for u in units()}
    P, U = len(phrases), len(ok)

    unit_list, triples, tix, t_units = [], [], {}, []
    rel, ctx = Counter(), set()
    for j, r in enumerate(ok):
        unit_list.append({"key": r["key"], "ref": r["ref"], "heading": allu[r["key"]]["heading"],
                          "pids": r["pids"], "emb": prow[r["key"]]})
        for s, rl, o in r["triples"]:
            t = (s, rl, o)
            if t not in tix:
                tix[t] = len(triples)
                triples.append([pix[s], rl, pix[o], trow[triple_text(t)]])
                t_units.append(set())
                if s != o:
                    rel[tuple(sorted((pix[s], pix[o])))] += 1
            t_units[tix[t]].add(j)
            ctx.update({(j, pix[s]), (j, pix[o])})
    rel_ab = np.array(list(rel), np.int32).reshape(-1, 2)
    ctx_a = np.array(sorted(ctx), np.int32)
    df = np.bincount(ctx_a[:, 1], minlength=P).astype(np.int32)
    tu_ptr = np.cumsum([0] + [len(x) for x in t_units]).astype(np.int32)
    tu_idx = np.array([u for x in t_units for u in sorted(x)], np.int32)
    print(f"{P} phrases, {U} passages, {len(triples)} triples, {len(rel)} relation edges, {len(ctx)} context edges "
          f"({time.time() - t0:.0f}s)", flush=True)

    cit = np.array([is_citation(p) for p in phrases])
    print(f"synonyms as written ({cit.sum()} citation phrases left out)", flush=True)
    syn_idx, syn_sim = knn(pmat, cit)
    var = abbr_embeddings(phrases)
    rows = np.array(sorted(var))
    v = np.stack([var[i] for i in rows]).astype(np.float32)
    pmat[rows] = v / np.linalg.norm(v, axis=1, keepdims=True)
    print("synonyms with abbreviations written out", flush=True)
    abbr_idx, abbr_sim = knn(pmat, cit)
    del pmat

    meta = {"phrases": phrases, "units": unit_list, "triples": triples, "k_nn": K_NN, "min_sim": MIN_SIM,
            "built": time.strftime("%Y-%m-%dT%H:%M:%S")}
    line = json.dumps(meta, ensure_ascii=False)
    assert len(json.loads(line)["triples"]) == len(triples)
    np.savez(OUT / "graph.npz", rel_ab=rel_ab, rel_w=np.array(list(rel.values()), np.int32), ctx=ctx_a, df=df,
             tu_ptr=tu_ptr, tu_idx=tu_idx, citation=cit, abbr_rows=rows.astype(np.int32),
             syn_idx=syn_idx, syn_sim=syn_sim, syn_abbr_idx=abbr_idx, syn_abbr_sim=abbr_sim)
    (OUT / "graph.json").write_text(line)
    print(f"written ({time.time() - t0:.0f}s)")


def check():
    g = np.load(OUT / "graph.npz")
    meta = json.loads((OUT / "graph.json").read_text())
    ph = meta["phrases"]
    print(f"{len(ph)} phrases, {len(meta['units'])} passages, {len(meta['triples'])} triples")
    print(f"relation edges {len(g['rel_w'])}, context edges {len(g['ctx'])}, citation phrases {g['citation'].sum()}, "
          f"phrases with abbreviations {len(g['abbr_rows'])}")
    for name in ("syn", "syn_abbr"):
        sim = g[f"{name}_sim"].astype(np.float32)
        print(name + " (neighbour entries, top " + str(meta["k_nn"]) + " per phrase): " + ", ".join(f">= {th}: {int((sim >= th).sum())} entries"
                                      for th in (0.8, 0.85, 0.9)))
    deg = np.bincount(g["rel_ab"].ravel(), weights=np.repeat(g["rel_w"], 2), minlength=len(ph))
    print("hubs (relation degree):", ", ".join(f"{ph[i]} {int(deg[i])}" for i in np.argsort(-deg)[:12]))
    print("hubs (passages):", ", ".join(f"{ph[i]} {g['df'][i]}" for i in np.argsort(-g["df"])[:12]))
    ix = {p: i for i, p in enumerate(ph)}
    for p in TEST:
        if p not in ix:
            print(f"{p}: not a phrase")
            continue
        for name in ("syn", "syn_abbr"):
            idx, sim = g[f"{name}_idx"][ix[p]], g[f"{name}_sim"][ix[p]]
            print(f"{p} [{name}]: " + "; ".join(f"{ph[j]} {s:.2f}" for j, s in zip(idx[:8], sim[:8]) if j >= 0))


if __name__ == "__main__":
    {"build": build, "check": check}[sys.argv[1]]()
