"""Source: our law corpus (phase 3) as one SQLite file with a full-text index per language (FTS5, BM25).

Passages come from bot/corpus/passages.py (index/passages/<source>.jsonl: Fedlex articles and annexes, BSV directive
Rz or pages, OAK BV, AHV/IV leaflets). The index is index/law.sqlite (derived, not versioned):
  passage        one row per passage: reference, act (SR number, article) or document (Rz), validity, text
  fts_de/fr/it   FTS5 over ref, heading, title, text of that language's passages (external content = passage),
                 except tables of contents (toc = 1, see is_toc);
                 tokenizer unicode61 with diacritics folded; ranked by BM25 with column weights WEIGHTS
Validity: a passage applies in a period [d1, d2] when (valid_from is null or valid_from <= d2) and (valid_to is null
or valid_to >= d1); valid_to is the last day in force. `as_of` is a date (d1 = d2) or a year (the whole year, so a
rule changed during the exam year comes in both versions).

Usage:
  uv run bot/sources/law.py build                                   # (re)build the index from index/passages/
  uv run bot/sources/law.py search "<words>" [--lang de] [--as-of 2024-01-01] [--k 10] [--sources fedlex,bsv_vollzug]
  uv run bot/sources/law.py get <SR or act> <article> [--lang de] [--as-of ...]   # e.g. get IVG 28a
  uv run bot/sources/law.py rz <document> <Rz> [--lang de] [--as-of ...]          # e.g. rz WEL 3421.01
"""
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "collectors"))
from citations import ACTS

ROOT = Path(__file__).resolve().parents[2]
PASSAGES = ROOT / "index" / "passages"
DB = ROOT / "index" / "law.sqlite"
SOURCES = ("fedlex", "bsv_vollzug", "oak_bv", "ahv_iv_merkblaetter")
LANGS = ("de", "fr", "it")
WEIGHTS = (2.0, 2.0, 0.5, 1.0)  # ref, heading, title, text
MAX_TERMS = 80
COLS = ("pid", "source", "lang", "ref", "doc", "sr", "art", "rz", "doc_type", "title", "heading", "valid_from",
        "valid_to", "versions", "toc", "text")
DOTS = re.compile(r"(?:\.\s?){5,}|(?:…\s?){3,}")
ART = re.compile(r"^(?:Art\.|Anhang|Annexe|Allegato)\s*(\S+)")
RZ = re.compile(r"^Rz\s+(\S+)\s+(.+)$")


def act_key(name: str) -> str:
    """'BVV2', 'BVV 2' -> 'BVV2'; used to match Fedlex refs and citation abbreviations alike."""
    return re.sub(r"\s+", "", name)


def row(p: dict) -> tuple:
    art = rz = None
    if p["source"] == "fedlex":
        doc = p["act"]
        m = ART.match(p["ref"])
        art = (("Anhang " if not p["ref"].startswith("Art.") else "") + m.group(1)) if m else None
    else:
        doc = p.get("doc")
        m = RZ.match(p["ref"])
        if m:
            rz, doc = m.group(1), m.group(2) if p["source"] == "bsv_vollzug" else doc
    return (p["id"], p["source"], p["lang"], p["ref"], act_key(doc) if p["source"] == "fedlex" else doc, p.get("sr"),
            art, rz, p.get("doc_type"), p.get("title"), p.get("heading"), p.get("valid_from"), p.get("valid_to"),
            p.get("versions"), int(is_toc(p)), p["text"])


def is_toc(p: dict) -> bool:
    """Table of contents of a directive or OAK document (dotted leaders, at least a fifth of the text): kept in
    passage, left out of the full-text index. Fedlex is exempt: there a PDF index can trail a real article."""
    runs = DOTS.findall(p["text"])
    return p["source"] != "fedlex" and len(runs) >= 3 and sum(map(len, runs)) >= 0.2 * len(p["text"])


def build(path: Path = DB):
    t0 = time.time()
    tmp = path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.execute("pragma journal_mode = off")
    db.execute("pragma synchronous = off")
    db.execute(f"create table passage (id integer primary key, {', '.join(COLS)})")
    n = 0
    for src in SOURCES:
        with open(PASSAGES / f"{src}.jsonl") as f:
            batch = []
            for line in f:
                batch.append(row(json.loads(line)))
                if len(batch) == 20000:
                    db.executemany(f"insert into passage ({', '.join(COLS)}) values ({', '.join('?' * len(COLS))})", batch)
                    n += len(batch)
                    batch = []
            db.executemany(f"insert into passage ({', '.join(COLS)}) values ({', '.join('?' * len(COLS))})", batch)
            n += len(batch)
        print(f"{src}: {n} rows so far ({time.time() - t0:.0f}s)", flush=True)
    db.execute("create index passage_art on passage (sr, art, lang)")
    db.execute("create index passage_doc on passage (doc, rz, lang)")
    db.execute("create unique index passage_pid on passage (pid)")
    for lang in LANGS:
        db.execute(f"create virtual table fts_{lang} using fts5(ref, heading, title, text, content='passage', "
                   f"content_rowid='id', tokenize='unicode61 remove_diacritics 2')")
        db.execute(f"insert into fts_{lang} (rowid, ref, heading, title, text) "
                   f"select id, ref, heading, title, text from passage where lang = ? and not toc", (lang,))
        db.execute(f"insert into fts_{lang} (fts_{lang}) values ('optimize')")
        print(f"fts_{lang} built ({time.time() - t0:.0f}s)", flush=True)
    db.commit()
    # check before replacing the old index: every passage is in, every language is searchable
    total = sum(sum(1 for _ in open(PASSAGES / f"{s}.jsonl")) for s in SOURCES)
    assert db.execute("select count(*) from passage").fetchone()[0] == total == n, "row count differs from passages"
    for lang in LANGS:
        assert db.execute(f"select count(*) from fts_{lang} where fts_{lang} match 'rente OR rente OR pension'").fetchone()[0] > 0
    db.close()
    tmp.replace(path)
    print(f"{path.relative_to(ROOT)}: {n} passages, {path.stat().st_size / 1e6:.0f} MB, {time.time() - t0:.0f}s")


VALID = "(p.valid_from is null or p.valid_from <= :d2) and (p.valid_to is null or p.valid_to >= :d1)"


def period(as_of: str | None) -> dict:
    """'2024' -> 2024-01-01 .. 2024-12-31; '2024-03-01' -> that day; None -> no filter."""
    if not as_of:
        return {"d1": None, "d2": None}
    as_of = str(as_of)
    return {"d1": f"{as_of}-01-01", "d2": f"{as_of}-12-31"} if len(as_of) == 4 else {"d1": as_of, "d2": as_of}


class Law:
    def __init__(self, path: Path = DB):
        self.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self.db.row_factory = sqlite3.Row

    def _rows(self, sql: str, args: dict) -> list[dict]:
        return [dict(r) for r in self.db.execute(sql, args)]

    def search(self, query: str, lang: str = "de", as_of: str | None = None, k: int = 10,
               sources: list[str] | None = None, match: str | None = None) -> list[dict]:
        """BM25 search. query: free text, every word of 3+ letters OR-ed; or match: a ready FTS5 expression."""
        if match is None:
            terms = list(dict.fromkeys(w.lower() for w in re.findall(r"[^\W\d_]{3,}", query)))[:MAX_TERMS]
            if not terms:
                return []
            match = " OR ".join(f'"{t}"' for t in terms)
        fts = f"fts_{lang}"
        where = [f"{fts} match :m"]
        if as_of:
            where.append(VALID)
        if sources:
            where.append(f"p.source in ({', '.join(repr(s) for s in sources)})")
        sql = (f"select p.*, bm25({fts}, {', '.join(map(str, WEIGHTS))}) as score from {fts} "
               f"join passage p on p.id = {fts}.rowid where {' and '.join(where)} order by score limit :k")
        return self._rows(sql, {"m": match, "k": k, **period(as_of)})

    def article(self, act: str, art: str, lang: str = "de", as_of: str | None = None) -> list[dict]:
        """Article (or 'Anhang N') of an act by SR number or abbreviation (any language, 'BVV 2' = 'BVV2')."""
        sr = act if re.match(r"^[\d.]+$", act) else ACTS.get(act) or ACTS.get(re.sub(r"(\D)(\d)$", r"\1 \2", act))
        key = "sr = :a" if sr else "doc = :a"
        sql = (f"select * from passage p where {key} and replace(art, ' ', '') = :art and lang = :l"
               + (f" and {VALID}" if as_of else "") + " order by valid_from")
        return self._rows(sql, {"a": sr or act_key(act), "art": re.sub(r"\s+", "", art), "l": lang, **period(as_of)})

    def near(self, act: str, art: str, lang: str = "de", as_of: str | None = None, span: int = 2) -> list[dict]:
        """Articles of the same act whose number is within `span` of art's (28a -> 26 .. 30, with letters and
        suffixes), art itself left out, nearest first."""
        m = re.match(r"\d+", art.strip())
        if not m:
            return []
        n = int(m.group(0))
        sr = act if re.match(r"^[\d.]+$", act) else ACTS.get(act) or ACTS.get(re.sub(r"(\D)(\d)$", r"\1 \2", act))
        key = "sr = :a" if sr else "doc = :a"
        sql = (f"select * from passage p where {key} and lang = :l and art glob '[0-9]*' "
               f"and cast(art as integer) between :lo and :hi and replace(art, ' ', '') != :art"
               + (f" and {VALID}" if as_of else "") + " order by abs(cast(art as integer) - :n), art, valid_from")
        return self._rows(sql, {"a": sr or act_key(act), "l": lang, "lo": n - span, "hi": n + span, "n": n,
                                "art": re.sub(r"\s+", "", art), **period(as_of)})

    def by_pids(self, pids: list[str]) -> list[dict]:
        """Passages by pid, in the order given (for searches outside SQLite, e.g. bot/sources/dense.py)."""
        if not pids:
            return []
        rows = {r["pid"]: r for r in self._rows(
            f"select * from passage p where pid in ({', '.join('?' * len(pids))})", pids)}
        return [rows[p] for p in pids if p in rows]

    def rz(self, doc: str, rz: str, lang: str = "de", as_of: str | None = None) -> list[dict]:
        """Rz of a BSV directive (short name as in the refs: 'WEL', 'KSIH', 'RWL') or another document."""
        sql = ("select * from passage p where doc = :doc and rz = :rz and lang = :l"
               + (f" and {VALID}" if as_of else "") + " order by valid_from")
        return self._rows(sql, {"doc": doc, "rz": rz, "l": lang, **period(as_of)})


_INDEX: Law | None = None


def index() -> Law:
    global _INDEX
    if _INDEX is None:
        _INDEX = Law()
    return _INDEX


def show(rows: list[dict], width: int = 300):
    for r in rows:
        score = f" {r['score']:.1f}" if "score" in r else ""
        print(f"---{score} {r['ref']} [{r['valid_from']} – {r['valid_to']}] {r['heading'] or ''}")
        print("   ", r["text"][:width].replace("\n", " "))


if __name__ == "__main__":
    args, opts = [], {}
    it = iter(sys.argv[1:])
    for a in it:
        if a.startswith("--"):
            opts[a[2:].replace("-", "_")] = next(it)
        else:
            args.append(a)
    lang, as_of = opts.get("lang", "de"), opts.get("as_of")
    if args[0] == "build":
        build()
    elif args[0] == "search":
        t = time.time()
        rows = index().search(args[1], lang, as_of, int(opts.get("k", 10)),
                              opts["sources"].split(",") if "sources" in opts else None)
        show(rows)
        print(f"\n{len(rows)} passages, {time.time() - t:.2f}s")
    elif args[0] == "get":
        show(index().article(args[1], args[2], lang, as_of), 1500)
    elif args[0] == "rz":
        show(index().rz(args[1], args[2], lang, as_of), 1500)
    else:
        sys.exit(__doc__)
