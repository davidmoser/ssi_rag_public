"""Source: the structure graph of the law corpus (phase 4 step 1): articles and Rz as nodes, citations as edges.

Built from index/law.sqlite (German passages), stored in index/graph.sqlite (derived, not versioned):
  node          one row per article (Fedlex: SR number + article, all versions) or other passage reference
                (BSV/OAK Rz or page, leaflet section); validity = from its first to its last version
  node_passage  the passages (versions) of a node, with their validity
  label         Fedlex article labels: headings and section path of all versions, act title; FTS5 over them
                (`label_fts`), the bot's entry point besides the articles the model names
  edge          src cites dst, from collectors/citations.py over the passage text, with the validity of the citing
                passage (versions with the same citation are merged into one interval). A citation without an act
                is the citing article's own act (Fedlex only; dropped in other documents and when "des ...gesetzes"
                or the like follows). Before parsing: amendment footnotes of PDF versions removed, footnote numbers
                glued to an act name split off ("ATSG163"). Type *next*: consecutive articles of an act (28, 28a, 29),
                valid where both are.

Query (GraphIndex.retrieve): seeds = named articles + label search hits; personalized PageRank over the edges valid
in the question's period (both directions, reverse weight `rev`, next-article weight `w_next`); the best Fedlex articles and the best other
passages go to the prompt. No search over passage text.

Usage:
  uv run bot/sources/graph.py build
  uv run bot/sources/graph.py node "831.20:28"          # a node with its edges (as key, or IVG 28)
  uv run bot/sources/graph.py labels "<words>" [--as-of 2024]
"""
import re
import sqlite3
import sys
import time
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "collectors"))
from citations import ACTS, find_citations  # noqa: E402

from bot.sources.law import DB as LAW_DB, period  # noqa: E402

DB = ROOT / "index" / "graph.sqlite"
LANG = "de"
OPEN = 99991231

FOOTNOTE = re.compile(
    r"\b\d{1,4}\s+(?:Fassung gemäss|Eingefügt durch|Aufgehoben durch|Berichtigt|Ausdruck gemäss|Bezeichnung gemäss|"
    r"Die Berichtigung|Ursprünglich|Siehe heute|Heute)\b[^()]{0,400}?\([^()]{0,200}\)\.?")
_PLAIN_ACTS = sorted((a for a in ACTS if not re.search(r"\d$", a) and a not in ("BVV", "OPP")), key=len, reverse=True)
GLUED = re.compile(r"\b(" + "|".join(re.escape(a) for a in _PLAIN_ACTS) + r")(\d{1,4})(?=[\s).,;:]|$)")
OTHER_ACT = re.compile(
    r"^\s*(?:,\s*)?(?:des|der|vom|zum|im)\s+(?:[\wäöüÄÖÜ.-]+\s+){0,3}?[\wäöüÄÖÜ-]*"
    r"(?:gesetz|gesetzes|verordnung|ordnung|abkommen|abkommens|übereinkommen|übereinkommens|reglement|reglements|"
    r"vertrag|vertrages|vertrags|BG|beschluss|beschlusses|Anhangs)\b", re.I)


def day(d: str | None, default: int) -> int:
    return int(d.replace("-", "")) if d else default


def clean(text: str) -> str:
    return GLUED.sub(r"\1", FOOTNOTE.sub(" ", text))


def citations(p: dict) -> list[str]:
    """Node keys cited by passage p (sr:art), before checking that the target exists."""
    text = clean(p["text"])
    out = []
    for c in find_citations(text):
        sr = c["sr"]
        if not sr:
            if c["act"] or p["source"] != "fedlex":
                continue
            after = text[c["offset"] + len(c["raw"]):c["offset"] + len(c["raw"]) + 120]
            if OTHER_ACT.match(after):
                continue
            sr = p["sr"]
        out.append(f"{sr}:{c['art']}")
    return out


def node_key(p: dict) -> str:
    if p["source"] == "fedlex" and p["art"]:
        return f"{p['sr']}:{p['art'].replace(' ', '')}"
    return f"{p['source']}:{p['ref']}"


SUFFIX = {s: i for i, s in enumerate(
    ["bis", "ter", "quater", "quinquies", "sexies", "septies", "octies", "novies", "decies"], 1)}


def art_order(art: str) -> tuple:
    """'28' < '28a' < '28b' < '28bis' < '28ter' < '29'."""
    m = re.match(r"(\d+)\s*([a-z]*)", art)
    num, suf = int(m.group(1)), m.group(2)
    return num, (0 if not suf else 100 + SUFFIX[suf] if suf in SUFFIX else ord(suf[0]) - 96), art


def merge(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Merge overlapping or adjacent [from, to] day intervals (yyyymmdd ints)."""
    out = []
    for a, b in sorted(intervals):
        if out:
            pa, pb = out[-1]
            nxt = pb if pb == OPEN else int((date(pb // 10000, pb // 100 % 100, pb % 100) + timedelta(days=1)).strftime("%Y%m%d"))
            if a <= nxt:
                out[-1] = (pa, max(pb, b))
                continue
        out.append((a, b))
    return out


def build(path: Path = DB):
    t0 = time.time()
    law = sqlite3.connect(f"file:{LAW_DB}?mode=ro", uri=True)
    law.row_factory = sqlite3.Row
    nodes: dict[str, dict] = {}
    passages: list[tuple] = []
    cites: dict[tuple[str, str], list] = defaultdict(list)
    n = 0
    for r in law.execute("select pid, source, ref, doc, sr, art, rz, title, heading, valid_from, valid_to, text "
                         "from passage where lang = ? and not toc", (LANG,)):
        p = dict(r)
        k = node_key(p)
        vf, vt = day(p["valid_from"], 0), day(p["valid_to"], OPEN)
        nd = nodes.setdefault(k, {"key": k, "source": p["source"], "sr": p["sr"], "art": (p["art"] or "").replace(" ", "") or None,
                                  "ref": p["ref"], "doc": p["doc"], "vf": vf, "vt": vt, "headings": [], "paths": [],
                                  "title": p["title"]})
        nd["vf"], nd["vt"] = min(nd["vf"], vf), max(nd["vt"], vt)
        if vf >= nd.get("latest", -1):
            nd["latest"], nd["title"], nd["ref"] = vf, p["title"], p["ref"]
        if p["heading"] and p["heading"] not in nd["headings"]:
            nd["headings"].append(p["heading"])
        passages.append((k, p["pid"], vf, vt))
        for dst in citations(p):
            if dst != k:
                cites[(k, dst)].append((vf, vt))
        n += 1
        if n % 50000 == 0:
            print(f"  {n} passages ({time.time() - t0:.0f}s)", flush=True)
    # section path: only in the passage file (XML versions); law.sqlite has no path column, read it from there
    import json
    from bot.sources.law import PASSAGES
    with open(PASSAGES / "fedlex.jsonl") as f:
        for line in f:
            if '"lang": "de"' not in line or '"path": null' in line:
                continue
            p = json.loads(line)
            m = re.match(r"^Art\.\s*(\S+)", p["ref"])
            k = f"{p['sr']}:{m.group(1)}" if m else None
            if k in nodes and p["path"] and p["path"] not in nodes[k]["paths"]:
                nodes[k]["paths"].append(p["path"])
    ids = {k: i for i, k in enumerate(nodes, 1)}
    edges, unresolved = [], 0
    for (src, dst), iv in cites.items():
        if dst not in ids:
            unresolved += 1
            continue
        for a, b in merge(iv):
            edges.append((ids[src], ids[dst], a, b, "cites"))
    n_cites = len(edges)
    # next: consecutive articles of an act (by number and suffix) whose validity overlaps
    by_act = defaultdict(list)
    for k, d in nodes.items():
        if d["source"] == "fedlex" and d["art"] and re.match(r"\d", d["art"]):
            by_act[d["sr"]].append(d)
    for arts in by_act.values():
        arts.sort(key=lambda d: art_order(d["art"]))
        for x, y in zip(arts, arts[1:]):
            a, b = max(x["vf"], y["vf"]), min(x["vt"], y["vt"])
            if a <= b:
                edges.append((ids[x["key"]], ids[y["key"]], a, b, "next"))
    print(f"{len(nodes)} nodes, {n_cites} cites edges, {len(edges) - n_cites} next edges, {unresolved} cited targets "
          f"not in the corpus ({time.time() - t0:.0f}s)", flush=True)

    tmp = path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript("""
        create table node (id integer primary key, key text unique, source text, sr text, art text, ref text,
                           doc text, valid_from integer, valid_to integer);
        create table node_passage (node integer, pid text, valid_from integer, valid_to integer);
        create table edge (src integer, dst integer, valid_from integer, valid_to integer, type text);
        create table label (node integer primary key, heading text, path text, title text);
    """)
    db.executemany("insert into node values (?,?,?,?,?,?,?,?,?)",
                   [(ids[k], k, d["source"], d["sr"], d["art"], d["ref"], d["doc"], d["vf"], d["vt"])
                    for k, d in nodes.items()])
    db.executemany("insert into node_passage values (?,?,?,?)", [(ids[k], pid, a, b) for k, pid, a, b in passages])
    db.executemany("insert into edge values (?,?,?,?,?)", edges)
    db.executemany("insert into label values (?,?,?,?)",
                   [(ids[k], " | ".join(d["headings"]), " | ".join(d["paths"]), d["title"])
                    for k, d in nodes.items() if d["source"] == "fedlex" and d["art"]])
    db.executescript("""
        create index node_passage_node on node_passage (node);
        create index edge_src on edge (src);
        create index edge_dst on edge (dst);
        create virtual table label_fts using fts5(heading, path, title, content='label', content_rowid='node',
                                                  tokenize='unicode61 remove_diacritics 2');
        insert into label_fts (label_fts) values ('rebuild');
    """)
    db.commit()
    # checks before replacing the old graph
    assert db.execute("select count(*) from node").fetchone()[0] == len(nodes)
    assert db.execute("select count(*) from node_passage").fetchone()[0] == len(passages) == n
    assert db.execute("select count(*) from edge").fetchone()[0] == len(edges) > 20000
    k28 = ids.get("831.20:28")
    assert k28 and db.execute("select count(*) from edge where src = ? and dst = ?", (k28, ids["830.1:8"])).fetchone()[0]
    assert db.execute("select count(*) from label_fts where label_fts match 'rente'").fetchone()[0] > 0
    db.close()
    tmp.replace(path)
    print(f"{path.relative_to(ROOT)}: {path.stat().st_size / 1e6:.0f} MB, {time.time() - t0:.0f}s")


def article_key(act: str, art: str) -> str | None:
    """'IVG', '28a' -> '831.20:28a' (abbreviation in any language, 'BVV2' = 'BVV 2', or an SR number)."""
    act = act.strip()
    sr = act if re.match(r"^[\d.]+$", act) else ACTS.get(act) or ACTS.get(re.sub(r"(\D)(\d)$", r"\1 \2", act)) \
        or ACTS.get(re.sub(r"\s+", " ", act))
    return f"{sr}:{re.sub(r'\s+', '', str(art))}" if sr else None


class GraphIndex:
    """The graph in memory (numpy arrays) for PageRank, plus SQLite for labels and passages."""

    def __init__(self, path: Path = DB):
        self.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.law = sqlite3.connect(f"file:{LAW_DB}?mode=ro", uri=True, check_same_thread=False)
        self.law.row_factory = sqlite3.Row
        rows = self.db.execute("select id, key, source, valid_from, valid_to from node order by id").fetchall()
        self.n = rows[-1]["id"] + 1
        self.key = {r["id"]: r["key"] for r in rows}
        self.id = {r["key"]: r["id"] for r in rows}
        self.fedlex = np.zeros(self.n, bool)
        self.fedlex[[r["id"] for r in rows if r["source"] == "fedlex"]] = True
        e = np.array(self.db.execute("select src, dst, valid_from, valid_to, type = 'next' from edge").fetchall(),
                     dtype=np.int64)
        self.src, self.dst, self.evf, self.evt, self.nxt = e[:, 0], e[:, 1], e[:, 2], e[:, 3], e[:, 4].astype(bool)

    @staticmethod
    def _days(as_of: str | None) -> tuple[int, int]:
        p = period(as_of)
        return (day(p["d1"], 0), day(p["d2"], OPEN)) if p["d1"] else (0, OPEN)

    def labels(self, words: list[str], as_of: str | None, k: int = 10) -> list[tuple[int, float]]:
        """Fedlex articles whose labels match the words (BM25; prefix match, so 'rente' finds 'Rentenanspruch')."""
        terms = list(dict.fromkeys(w.lower() for t in words for w in re.findall(r"[^\W\d_]{3,}", t)))[:60]
        if not terms:
            return []
        match = " OR ".join(f'"{t}"*' for t in terms)
        d1, d2 = self._days(as_of)
        sql = ("select n.id, bm25(label_fts, 3.0, 1.0, 0.3) as s from label_fts join node n on n.id = label_fts.rowid "
               "where label_fts match ? and n.valid_from <= ? and n.valid_to >= ? order by s limit ?")
        return [(r["id"], -r["s"]) for r in self.db.execute(sql, (match, d2, d1, k))]

    def ppr(self, seeds: dict[int, float], as_of: str | None, alpha: float = 0.5, rev: float = 1.0,
            w_next: float = 0.0, iters: int = 30) -> np.ndarray:
        """Personalized PageRank: walk on as_of's edges (citing -> cited weight 1, back with weight rev; next
        article both ways with weight w_next, 0 = left out), restart at the seeds with probability 1 - alpha. Dead
        ends return their mass to the seeds."""
        d1, d2 = self._days(as_of)
        m = (self.evf <= d2) & (self.evt >= d1)
        if not w_next:
            m &= ~self.nxt
        s, d, nx = self.src[m], self.dst[m], self.nxt[m]
        a = np.concatenate([s, d])
        b = np.concatenate([d, s])
        w = np.concatenate([np.where(nx, w_next, 1.0), np.where(nx, w_next, rev)])
        # one edge per (a, b) pair: versions with gaps can leave duplicates
        pair = a * self.n + b
        _, first = np.unique(pair, return_index=True)
        a, b, w = a[first], b[first], w[first]
        out = np.bincount(a, weights=w, minlength=self.n)
        tw = w / out[a]
        restart = np.zeros(self.n)
        for i, x in seeds.items():
            restart[i] += x
        if restart.sum() <= 0:
            return restart
        restart /= restart.sum()
        p = restart.copy()
        for _ in range(iters):
            moved = np.bincount(b, weights=p[a] * tw, minlength=self.n)
            lost = p.sum() - moved.sum()
            p = (1 - alpha) * restart + alpha * (moved + lost * restart)
        return p

    def passage(self, node: int, as_of: str | None) -> dict | None:
        """The node's latest passage version valid in the period."""
        d1, d2 = self._days(as_of)
        r = self.db.execute("select pid from node_passage where node = ? and valid_from <= ? and valid_to >= ? "
                            "order by valid_from desc limit 1", (node, d2, d1)).fetchone()
        if not r:
            return None
        row = self.law.execute("select * from passage where pid = ?", (r["pid"],)).fetchone()
        return dict(row) if row else None

    def neighbours(self, node: int, as_of: str | None) -> tuple[list[int], list[int]]:
        d1, d2 = self._days(as_of)
        m = (self.evf <= d2) & (self.evt >= d1)
        return (sorted(set(self.dst[m & (self.src == node)].tolist())),
                sorted(set(self.src[m & (self.dst == node)].tolist())))

    def retrieve(self, question: str, lang: str, as_of: str, plan_: dict, k_fedlex: int = 20, k_other: int = 5,
                 k_labels: int = 10, alpha: float = 0.5, rev: float = 1.0, hub: float = 0.0,
                 w_named: float = 1.0, w_label: float = 0.5, entry: str = "both",
                 w_next: float = 0.0) -> tuple[list[dict], dict]:
        """Seeds from the plan's articles and a label search with the plan's keywords and the question's words,
        PageRank, then the k_fedlex best Fedlex articles and the k_other best other passages valid in as_of.
        hub > 0 divides each non-seed score by (degree + 1) ** hub."""
        if lang != LANG:
            raise ValueError(f"the structure graph is built from {LANG} passages only")
        seeds: dict[int, float] = defaultdict(float)
        named = []
        if entry in ("both", "named"):
            for a in plan_.get("articles") or []:
                k = article_key(str(a.get("act", "")), str(a.get("art", "")))
                if k in self.id:
                    seeds[self.id[k]] += w_named
                    named.append(k)
        label_hits = []
        if entry in ("both", "labels"):
            for words in (plan_.get("keywords") or [], [question]):
                hits = self.labels(words, as_of, k_labels)
                for rank, (i, _) in enumerate(hits):
                    seeds[i] += w_label / (1 + rank) ** 0.5
                label_hits.append([self.key[i] for i, _ in hits])
        record = {"step": "graph_search", "as_of": str(as_of), "named": named, "labels": label_hits,
                  "params": {"k_fedlex": k_fedlex, "k_other": k_other, "k_labels": k_labels, "alpha": alpha, "rev": rev,
                             "hub": hub, "w_named": w_named, "w_label": w_label, "entry": entry, "w_next": w_next}}
        if not seeds:
            record["picked"] = []
            return [], record
        p = self.ppr(dict(seeds), as_of, alpha, rev, w_next)
        if hub:
            deg = np.bincount(self.src, minlength=self.n) + np.bincount(self.dst, minlength=self.n)
            factor = (deg + 1.0) ** -hub
            factor[list(seeds)] = 1.0
            p = p * factor
        order = np.argsort(-p)
        fed, other, picked = [], [], []
        for i in order[:2000]:
            if p[i] <= 0 or (len(fed) >= k_fedlex and len(other) >= k_other):
                break
            bucket = fed if self.fedlex[i] else other
            if len(bucket) >= (k_fedlex if self.fedlex[i] else k_other):
                continue
            row = self.passage(int(i), as_of)
            if row:
                bucket.append(row)
                picked.append({"key": self.key[int(i)], "score": round(float(p[i]), 6), "seed": int(i) in seeds})
        record["picked"] = picked
        return fed + other, record


PLAN_PROMPT = """You choose entry points into a graph of Swiss social insurance law for the exam question below. The \
graph's nodes are the articles of the federal acts and ordinances; each article has a short heading (Randtitel / \
Sachüberschrift) and sits in a section of its act. Do not answer the question.

<question>
{question}
</question>

Return JSON only, no other text:
{{"articles": [{{"act": "IVG", "art": "28a"}}], "keywords": ["..."]}}

- articles: up to 10 articles of federal acts or ordinances that most likely hold the rules the question needs, with \
the usual German abbreviation (AHVG, AHVV, IVG, IVV, ELG, ELV, BVG, BVV 2, FZG, FZV, WEFV, UVG, UVV, ATSG, ATSV, \
AVIG, AVIV, EOG, EOV, KVG, KVV, FamZG, FamZV, MVG, ZGB, OR, DBG, ...). "art" is the number with its letter or suffix \
(28a, 21bis); "Anhang 3" for an annex. Only articles you are fairly sure of.
- keywords: 5 to 15 words in {language} as they would appear in the headings of the relevant articles and sections \
(e.g. Hilflosenentschädigung, Anspruch, Bemessung, Wartezeit, Beitragspflicht). No numbers, no act abbreviations."""


async def plan(model, question: str, lang: str) -> dict:
    """Entry articles and heading keywords from one model call; an unreadable reply gives an empty plan."""
    from bot.sources.law_query import LANG_NAME, parse_json
    reply = await model.generate(PLAN_PROMPT.format(language=LANG_NAME[lang], question=question))
    try:
        out = parse_json(reply.completion)
    except ValueError as e:
        return {"articles": [], "keywords": [], "error": str(e), "raw": reply.completion[:2000]}
    return {"articles": [a for a in out.get("articles") or [] if isinstance(a, dict) and a.get("act") and a.get("art")][:10],
            "keywords": [str(t) for t in out.get("keywords") or [] if str(t).strip()][:20]}


HEADER = ("Passages from Swiss federal law (acts and ordinances, Fedlex) and federal practice (BSV directives, OAK BV, "
          "AHV/IV leaflets), chosen for this question from a graph of the articles and their cross-references, in the "
          "version in force in {as_of}. Use them where they apply and cite them by their reference. They can miss the "
          "decisive rule and can include unrelated passages: rely on your own knowledge where they do not cover a point.")


_INDEX: GraphIndex | None = None


def index() -> GraphIndex:
    global _INDEX
    if _INDEX is None:
        _INDEX = GraphIndex()
    return _INDEX


if __name__ == "__main__":
    args = sys.argv[1:]
    opt = lambda name, default=None: args[args.index(name) + 1] if name in args else default  # noqa: E731
    if args[:1] == ["build"]:
        build()
    elif args[:1] == ["node"]:
        g = index()
        key = args[1] if ":" in args[1] else article_key(*args[1].rsplit(" ", 1))
        i = g.id[key]
        out, inc = g.neighbours(i, opt("--as-of"))
        print(key, g.passage(i, opt("--as-of"))["ref"] if g.passage(i, opt("--as-of")) else "")
        print("cites:", [g.key[j] for j in out])
        print("cited by:", [g.key[j] for j in inc][:60], f"({len(inc)})")
    elif args[:1] == ["labels"]:
        g = index()
        for i, s in g.labels([args[1]], opt("--as-of")):
            r = g.db.execute("select l.heading, n.ref from label l join node n on n.id = l.node where l.node = ?", (i,)).fetchone()
            print(f"{s:6.2f}  {r['ref']}: {r['heading']}")
    else:
        sys.exit(__doc__)
