"""Concept graph (phase 4 step 2), query step, as in HippoRAG 2.

1. The question is embedded (Qwen query instruction) and matched to the triple texts: top 5 by cosine.
2. The model keeps the triples that fit the question (`filter_triples`, one call).
3. Seeds: the phrases of the kept triples, each weighted by its triple's score (min-max over all triples) divided by
   the number of passages the phrase occurs in; plus every passage valid at the law date, weighted by its question
   similarity (min-max) x 0.05. No triple kept: the passage similarity alone ranks.
4. Personalized PageRank (damping 0.5) over relation, passage-phrase and synonym edges (synonym table and threshold
   are parameters), then the best passages valid at the law date, one per article, up to k articles.

Only German Fedlex passages since 2017 without OR and ZGB are in the graph (concept_extract.py).
"""
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import scipy.sparse as sp

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from bot.sources.concept_embed import load  # noqa: E402
from bot.sources.law import DB as LAW_DB  # noqa: E402

GRAPH = ROOT / "index" / "concept"
TOP_TRIPLES, PASSAGE_W, DAMPING, ITER = 5, 0.05, 0.5, 40

FILTER_PROMPT = """You select facts for answering a question on Swiss social insurance law. The facts are triples \
(subject, relation, object) from a knowledge graph built from the federal acts and ordinances; they are the \
candidates closest to the question.

Question:
{question}

Candidate facts:
{facts}

Keep the facts that help to answer the question: the right insurance branch, situation and rule. Drop facts that only \
share words with it. Answer with JSON only: {{"keep": [numbers of the kept facts]}}, or {{"keep": []}} if none fits."""


def parse_keep(text: str, n: int) -> list[int]:
    data, _ = json.JSONDecoder().raw_decode(text[text.index("{"):])
    return sorted({int(i) for i in data["keep"] if 1 <= int(i) <= n})


async def filter_triples(model, question: str, cands: list[dict]) -> list[int]:
    """Indices (0-based) of the candidates the model keeps."""
    facts = "\n".join(f"{i}. ({c['text']})" for i, c in enumerate(cands, 1))
    reply = await model.generate(FILTER_PROMPT.format(question=question, facts=facts))
    return [i - 1 for i in parse_keep(reply.completion, len(cands))]


class ConceptIndex:
    def __init__(self):
        g = np.load(GRAPH / "graph.npz")
        meta = json.loads((GRAPH / "graph.json").read_text())
        self.g, self.phrases, self.units, triples = g, meta["phrases"], meta["units"], meta["triples"]
        self.P, self.U = len(self.phrases), len(self.units)
        self.df = np.maximum(g["df"], 1)
        self.t_ids, self.tmat = load("triple")              # one row per triple text
        _, self.pmat = load("passage")
        self.pmat = self.pmat[[u["emb"] for u in self.units]]
        self.row_triples: dict[int, list[int]] = {}
        for i, t in enumerate(triples):
            self.row_triples.setdefault(t[3], []).append(i)
        self.t_so = np.array([[t[0], t[2]] for t in triples], np.int64)
        self.t_ptr, self.t_unit = g["tu_ptr"], g["tu_idx"]
        law = sqlite3.connect(f"file:{LAW_DB}?mode=ro", uri=True)
        pid = {p: (sr, art) for p, sr, art in law.execute(
            "select pid, sr, art from passage where source = 'fedlex' and lang = 'de'")}
        self.sr_art = [pid[u["pids"][0][0]] for u in self.units]
        self.unit_ix = {u["key"]: j for j, u in enumerate(self.units)}
        self._mats: dict = {}

    # --- graph ---
    def matrix(self, syn: str | None, th: float) -> sp.csr_matrix:
        """Column-normalized transition matrix; synonym table `syn` ('syn', 'syn_abbr' or None) at threshold th."""
        key = (syn, th)
        if key not in self._mats:
            n, g = self.P + self.U, self.g
            rel = sp.coo_matrix((g["rel_w"].astype(np.float32), (g["rel_ab"][:, 0], g["rel_ab"][:, 1])), (n, n))
            ctx = sp.coo_matrix((np.ones(len(g["ctx"]), np.float32), (g["ctx"][:, 0] + self.P, g["ctx"][:, 1])), (n, n))
            w = (rel + rel.T + ctx + ctx.T).tocsr()
            if syn:
                idx, sim = g[f"{syn}_idx"], g[f"{syn}_sim"].astype(np.float32)
                r, c = np.nonzero((sim >= th) & (idx >= 0))
                s = sp.coo_matrix((sim[r, c], (r, idx[r, c])), (n, n)).tocsr()
                w = w + s.maximum(s.T)
            col = np.asarray(w.sum(0)).ravel()
            self._mats[key] = (w @ sp.diags(np.where(col > 0, 1 / np.maximum(col, 1e-12), 0))).tocsr()
        return self._mats[key]

    def valid(self, year: str) -> np.ndarray:
        a, b = f"{year}-01-01", f"{year}-12-31"
        return np.array([any(f <= b and (t is None or t >= a) for _, f, t in u["pids"]) for u in self.units])

    # --- steps ---
    def candidates(self, qvec: np.ndarray, k: int = TOP_TRIPLES) -> list[dict]:
        s = self.tmat @ qvec
        lo, hi = s.min(), s.max()
        top = np.argsort(-s)[:k]
        return [{"row": int(r), "text": self.t_ids[r], "sim": float(s[r]), "score": float((s[r] - lo) / (hi - lo))}
                for r in top]

    def ranked(self, scores: np.ndarray, ok: np.ndarray, k: int) -> list[dict]:
        out, seen = [], set()
        for j in np.argsort(-scores):
            if not ok[j] or scores[j] <= 0:
                continue
            sr, art = self.sr_art[j]
            if (sr, art) in seen:
                continue
            seen.add((sr, art))
            out.append({"source": "fedlex", "sr": sr, "art": art, "ref": self.units[j]["ref"],
                        "key": self.units[j]["key"], "score": float(scores[j])})
            if len(out) == k:
                break
        return out

    def dense(self, qvec: np.ndarray, year: str, k: int) -> list[dict]:
        s = self.pmat @ qvec
        return self.ranked(s - s.min() + 1e-9, self.valid(year), k)

    def entry(self, cands: list[dict], keep: list[int], year: str, k: int) -> list[dict]:
        """The passages of the kept triples alone, by triple score (no walk)."""
        sc = np.zeros(self.U)
        for i in keep:
            for t in self.row_triples[cands[i]["row"]]:
                for u in self.t_unit[self.t_ptr[t]:self.t_ptr[t + 1]]:
                    sc[u] = max(sc[u], cands[i]["score"] + 1e-6)
        return self.ranked(sc, self.valid(year), k)

    def retrieve(self, qvec: np.ndarray, cands: list[dict], keep: list[int], year: str, k: int = 20,
                 syn: str | None = "syn_abbr", th: float = 0.8) -> tuple[list[dict], dict]:
        ok = self.valid(year)
        ps = self.pmat @ qvec
        ps = np.where(ok, (ps - ps[ok].min()) / (ps[ok].max() - ps[ok].min()), 0)
        if not keep:
            return self.ranked(ps + 1e-9 * ok, ok, k), {"fallback": True, "seeds": []}
        seed = np.zeros(self.P + self.U)
        for i in keep:
            for t in self.row_triples[cands[i]["row"]]:
                for p in self.t_so[t]:
                    seed[p] += cands[i]["score"] / self.df[p]
        seeds = [self.phrases[p] for p in np.nonzero(seed[:self.P])[0]]
        seed[self.P:] = ps * PASSAGE_W
        seed /= seed.sum()
        m, x = self.matrix(syn, th), seed.copy()
        for _ in range(ITER):
            x = (1 - DAMPING) * seed + DAMPING * (m @ x)
        return self.ranked(x[self.P:], ok, k), {"fallback": False, "seeds": seeds}


    def passages(self, found: list[dict], year: str) -> list[dict]:
        """The passage rows (law.sqlite) of the found units, in the version valid in `year` (the latest one)."""
        a, b = f"{year}-01-01", f"{year}-12-31"
        law = sqlite3.connect(f"file:{LAW_DB}?mode=ro", uri=True)
        law.row_factory = sqlite3.Row
        out = []
        for f in found:
            u = self.units[self.unit_ix[f["key"]]]
            pid = max((x for x in u["pids"] if x[1] <= b and (x[2] is None or x[2] >= a)), key=lambda x: x[1])[0]
            out.append(dict(law.execute("select * from passage where pid = ?", (pid,)).fetchone()))
        return out


HEADER = ("Passages from Swiss federal law (acts and ordinances, Fedlex; without OR and ZGB), chosen for this question "
          "from a concept graph of the statements they make, in the version in force in {as_of}. Use them where they "
          "apply and cite them by their reference. They can miss the decisive rule and can include unrelated passages: "
          "rely on your own knowledge where they do not cover a point.")


_INDEX: ConceptIndex | None = None


def index() -> ConceptIndex:
    global _INDEX
    if _INDEX is None:
        _INDEX = ConceptIndex()
    return _INDEX
