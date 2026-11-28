"""Phase 3 corpus: split our law sources into passages for the RAG search (PLAN.md step 1).

One passage = one article of an act (Fedlex), one Rz of a BSV/OAK directive, one numbered section of a leaflet. Each
carries its text, a citable reference ("Art. 4 IVG", "Rz 2511.02 WEL", "Merkblatt 6.11, Ziff. 2"), the document,
language and validity dates, so the search can keep only what was in force at a question's date.

Versions: every consolidation (Fedlex) or document version (BSV) is split; a passage whose text is identical in
consecutive versions is stored once, with valid_from of the first and valid_to of the last of those versions.

Output: index/passages/<source>.jsonl (not versioned, like all of index/). Licence notes are carried over: BSV, OAK and
leaflet passages are internal only.

Usage: uv run bot/corpus/passages.py [fedlex] [bsv_vollzug] [oak_bv] [ahv_iv_merkblaetter]   (default: all)
       uv run bot/corpus/passages.py show <source> <ref substring> [lang]
"""
import glob
import json
import re
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
TEXT = ROOT / "text"
OUT = ROOT / "index" / "passages"
MAX_CHARS = 4000  # longer passages are split into parts with the same reference
ALL = ["fedlex", "bsv_vollzug", "oak_bv", "ahv_iv_merkblaetter"]


def none(v):
    return None if v in (None, "None", "") else v


def day_before(d: str | None) -> str | None:
    return str(date.fromisoformat(d) - timedelta(days=1)) if d else None


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def chunks(text: str, limit: int = MAX_CHARS) -> list[str]:
    """Split a long text at sentence ends into parts of at most about `limit` characters."""
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    for sent in re.split(r"(?<=[.;:])\s+", text):
        if cur and len(cur) + len(sent) > limit:
            parts.append(cur)
            cur = ""
        cur = f"{cur} {sent}".strip()
    if cur:
        parts.append(cur)
    return parts


FOOTNOTE = re.compile(r"(?<=[^\W\d_][.,;:)»])\s?\d{1,3}\b|\s")


def merge_versions(versions: list[dict]) -> list[dict]:
    """versions: [{valid_from, valid_to, units: [passage dicts with 'key' and 'text']}] sorted by valid_from.
    A unit whose (key, text) continues unchanged from the previous version extends that passage's valid_to."""
    out, open_ = [], {}  # (key, text) -> passage still running
    for v in versions:
        now = {}
        for u in v["units"]:
            k = (u["key"], FOOTNOTE.sub("", u["text"]))  # footnote numbers change between versions
            if k in open_ and k not in now:
                p = open_[k]
                p["valid_to"] = v["valid_to"]
                p["versions"] += 1
            else:
                p = {**u, "valid_from": v["valid_from"], "valid_to": v["valid_to"], "versions": 1}
                out.append(p)
            now[k] = p
        open_ = now
    for p in out:
        p.pop("key")
    return out


# ---------------------------------------------------------------- Fedlex: one passage per article

def fedlex_acts() -> dict[str, dict]:
    acts = yaml.safe_load((ROOT / "meta/fedlex_acts.yaml").read_text())["acts"]
    return {a["cc"]: a for a in acts}


def article_units(doc: dict, short: str) -> list[dict]:
    units = []
    for a in doc.get("articles") or []:
        num = norm(a.get("num") or "")
        text = norm(a.get("text") or "")
        if not num or not text:
            continue
        path = " / ".join(c["label"] for c in a.get("path") or [] if c.get("label"))
        parts = chunks(text)
        for i, part in enumerate(parts, 1):
            units.append({"key": (num, i), "ref": f"{num} {short}", "part": i if len(parts) > 1 else None,
                          "heading": a.get("heading"), "path": path or None, "text": part})
    return units


def build_fedlex() -> list[dict]:
    acts = fedlex_acts()
    groups = defaultdict(list)  # (cc, lang) -> docs
    for f in glob.glob(str(TEXT / "fedlex/cc/**/*.json"), recursive=True):
        doc = json.loads(Path(f).read_text())
        if doc.get("doc_type") == "dispatch":
            continue
        cc_lang = doc["id"].removeprefix("fedlex:cc/")  # e.g. 1959/827_857_845/20250101/de
        cc, lang = "/".join(cc_lang.split("/")[:-2]), doc["lang"]
        if cc not in acts:
            continue
        groups[(cc, lang)].append(doc)
    out = []
    for (cc, lang), docs in sorted(groups.items()):
        act = acts[cc]
        docs.sort(key=lambda d: d["valid_from"] or "")
        # a version without parsed articles (a few unreadable 2012 PDFs) is skipped: the one before it runs on
        docs = [d for d in docs if d.get("articles")]
        for d, nxt in zip(docs, docs[1:]):
            if none(d["valid_to"]) and nxt["valid_from"] and d["valid_to"] < nxt["valid_from"]:
                d["valid_to"] = day_before(nxt["valid_from"])
        if not docs:
            continue
        versions = [{"valid_from": d["valid_from"], "valid_to": none(d["valid_to"]),
                     "units": [{**u, "doc_id": d["id"], "structure": d.get("structure")} for u in article_units(d, act["short"])]}
                    for d in docs]
        for p in merge_versions(versions):
            out.append({"source": "fedlex", "act": act["short"], "sr": act["sr"], "doc_type": act["doc_type"],
                        "title": docs[-1]["title"], "lang": lang, **p,
                        "licence": "Fedlex, official text (Art. 5 URG)"})
    return out


# ---------------------------------------------------------------- directives and leaflets: one passage per Rz

SUFFIX = r"(?:bis|ter|quater|quinquies|sexies|[a-z])"
RZ_LINE = re.compile(r"^(?:Rz\.?\s*)?(\d{1,4}(?:\.\d{1,3})?)\s?(" + SUFFIX + r")?$")
INLINE_RZ = re.compile(r"^(\d{4}(?:\.\d{1,2})?)\s+([A-ZÄÖÜ«].*)$")
MARKER = re.compile(r"^\d{1,2}/\d{2}$|^\d{1,2}\.\d{2}$")  # amendment marker beside an Rz, e.g. "1/21"
HEADING = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){1,5})\.?\s+([A-ZÄÖÜÉÈÀ«].{2,120})$")
PAGE_LINE = re.compile(r"^(?:-\s*)?\d{1,4}(?:\s*-)?$|^\d{1,4}\s*(?:von|de|di|/)\s*\d{1,4}$|^(?:Seite|Page|Pagina)\s+\d+", re.I)
SUFFIX_RANK = {s: i for i, s in enumerate(["", "a", "b", "bis", "c", "ter", "d", "quater", "e", "quinquies", "f", "sexies"], 0)}


def rz_key(num: str, suffix: str | None) -> tuple:
    return tuple(int(x) for x in num.split(".")) + (SUFFIX_RANK.get(suffix or "", 20),)


def clean_pages(pages: list[str]) -> list[list[str]]:
    """Lines per page without running headers/footers (lines repeated on many pages) and page-number lines."""
    lines_per_page = [[l.strip() for l in p.split("\n")] for p in pages]
    count = defaultdict(int)
    for ls in lines_per_page:
        for l in set(ls):
            if l and not RZ_LINE.match(l) and not MARKER.match(l):
                count[re.sub(r"\d+", "#", l)] += 1
    limit = max(3, len(pages) // 3)
    out = []
    for ls in lines_per_page:
        ls = [l for l in ls if not (l and count[re.sub(r"\d+", "#", l)] >= limit and len(l) < 150
                                    and not RZ_LINE.match(l) and not MARKER.match(l))]
        nonempty = [i for i, l in enumerate(ls) if l]
        for i in nonempty[:1] + nonempty[-1:]:  # first and last line of a page: page numbers
            if PAGE_LINE.match(ls[i]):
                ls[i] = ""
        out.append(ls)
    return out


def rz_split(pages: list[str], max_jump: int = 3000, decimals: bool = True) -> tuple[list[dict], list[dict]]:
    """Returns (rz units, preamble lines as one unit list). An Rz is a line holding only a number (optionally a
    suffix), followed after optional amendment markers by text; numbers must rise through the document (rejects
    footnote and page numbers) and a run of number-only lines (TOC, footnote blocks) is not an Rz."""
    lines = []
    for pno, ls in enumerate(clean_pages(pages), 1):
        for l in ls:
            m = INLINE_RZ.match(l)  # "5005.1 Der Vorbezug ...": Rz and text on one line
            lines += [(pno, m.group(1)), (pno, m.group(2))] if m else [(pno, l)]
    # pass 1: candidate Rz lines
    cands = []  # (line index, key, rz, next text line index, markers)
    for i, (pno, l) in enumerate(lines):
        m = RZ_LINE.match(l)
        if not m or not ((decimals or "." not in m.group(1)) and not m.group(1).endswith(".00")):
            continue
        j, markers = i + 1, []
        while j < len(lines) and (not lines[j][1] or MARKER.match(lines[j][1])):
            if lines[j][1]:
                markers.append(lines[j][1])
            j += 1
        nxt = lines[j][1] if j < len(lines) else ""
        prev = next((x for _, x in reversed(lines[max(0, i - 3):i]) if x), "")
        if nxt and not RZ_LINE.match(nxt) and not RZ_LINE.match(prev):
            cands.append((i, rz_key(m.group(1), m.group(2)), m.group(1) + (m.group(2) or ""), j, markers))
    # pass 2: the longest strictly rising run of numbers (drops years, footnote and page numbers in between)
    import bisect
    tails, tail_idx, back = [], [], [None] * len(cands)
    for n, c in enumerate(cands):
        pos = bisect.bisect_left(tails, c[1])
        back[n] = tail_idx[pos - 1] if pos else None
        if pos == len(tails):
            tails.append(c[1]); tail_idx.append(n)
        else:
            tails[pos], tail_idx[pos] = c[1], n
    chosen, n = [], tail_idx[-1] if tail_idx else None
    while n is not None:
        chosen.append(cands[n]); n = back[n]
    chosen.reverse()
    kept, last = [], None
    for c in chosen:
        if c[1][0] <= (last[0] if last else 0) + max_jump:
            kept.append(c); last = c[1]
    starts = {c[0]: c for c in kept}
    # pass 3: cut the text at the chosen Rz lines
    units, pre, cur, section = [], [], None, None
    i = 0
    while i < len(lines):
        pno, l = lines[i]
        if i in starts:
            _, _, rz, j, markers = starts[i]
            cur = {"rz": rz, "page": pno, "markers": markers, "section": section, "lines": []}
            units.append(cur)
            i = j
            continue
        h = HEADING.match(l)
        if h and len(l) < 130:
            section = l
        (cur["lines"] if cur else pre).append(l)
        i += 1
    for u in units:
        # a section heading at the end of an Rz belongs to the next one
        while u["lines"] and (not u["lines"][-1] or HEADING.match(u["lines"][-1])):
            u["lines"].pop()
        u["text"] = dehyphen("\n".join(u.pop("lines")))
    return units, pre


def dehyphen(text: str) -> str:
    text = re.sub(r"\u00ad\s*", "", text)  # soft hyphens
    return norm(re.sub(r"(\w)-\n([a-zäöüéèàç])", r"\1\2", text))


def page_units(pages: list[str]) -> list[dict]:
    """Fallback for documents without Rz: one unit per page, long pages split."""
    units = []
    for pno, ls in enumerate(clean_pages(pages), 1):
        text = dehyphen("\n".join(ls))
        if len(text) > 40:
            units.append({"page": pno, "text": text})
    return units


XFA = "If this message is not eventually replaced by the proper contents"


def doc_units(doc: dict, name: str, min_rz: int = 5, **split) -> tuple[list[dict], str]:
    pages = [p for p in doc.get("pages") or [] if XFA not in p]
    rz, pre = rz_split(pages, **split)
    covered = sum(len(u["text"]) for u in rz)
    total = sum(len(norm(p)) for p in pages) or 1
    if len(rz) >= min_rz and covered / total > 0.4:
        units = []
        for u in rz:
            if not u["text"]:
                continue
            parts = chunks(u["text"])
            for k, part in enumerate(parts, 1):
                units.append({"key": (u["rz"], k), "ref": f"Rz {u['rz']} {name}", "part": k if len(parts) > 1 else None,
                              "page": u["page"], "heading": u["section"], "amended": u["markers"] or None, "text": part})
        return units, "rz"
    units = []
    for u in page_units(pages):
        parts = chunks(u["text"], 2500)
        for k, part in enumerate(parts, 1):
            units.append({"key": (u["page"], k), "ref": f"{name}, S. {u['page']}", "part": k if len(parts) > 1 else None,
                          "page": u["page"], "heading": None, "amended": None, "text": part})
    return units, "page"


def bsv_name(r: dict, doc: dict | None = None) -> str:
    short = (r.get("short") or "").strip()
    if not short and not r.get("title") and doc:  # untitled BV compilations: first line of the text
        first = next((l.strip() for p in doc.get("pages") or [] for l in p.split("\n") if len(l.strip()) > 5), "")
        return first[:60]
    if re.search(r"[A-Za-zÄÖÜ]", short) and len(short) <= 40:
        return short
    area = {"ahv": "AHV", "iv": "IV", "el": "EL", "bv": "BV", "eo": "EO", "fz": "FZ", "ul": "ÜL", "atsg": "ATSG"}.get(r.get("area"), "")
    kind = re.sub(r"\s*\(Archiv\)", "", r["folder_name"])
    return f"{area}-{kind} Nr. {short}" if short else (r.get("title") or "")[:60]


def build_bsv_vollzug() -> list[dict]:
    plan = [json.loads(l) for l in open(ROOT / "meta/bsv_vollzug_plan.jsonl")]
    manifest = {}
    for l in open(ROOT / "meta/manifest.jsonl"):
        r = json.loads(l)
        if r["source"] == "bsv_vollzug" and r.get("path_text"):
            manifest[r["id"]] = r
    groups = defaultdict(list)  # (doc_id, lang) -> plan rows with text
    for r in plan:
        if r["id"] in manifest and not r["folder_name"].startswith("Nachträge"):
            groups[(r["doc_id"], r["lang"])].append(r)
    out, kinds = [], defaultdict(int)
    for (doc_id, lang), rows in sorted(groups.items()):
        rows.sort(key=lambda r: r["version"])
        starts = [none(r["valid_from"]) or r["date_published"] for r in rows]
        versions = []
        for n, r in enumerate(rows):
            doc = json.loads((ROOT / manifest[r["id"]]["path_text"]).read_text())
            nxt = next((s for s in starts[n + 1:] if s and starts[n] and s > starts[n]), None)
            units, kind = doc_units(doc, bsv_name(r, doc))
            last_name = bsv_name(r, doc)
            kinds[kind] += 1
            versions.append({"valid_from": starts[n], "valid_to": day_before(nxt),
                             "units": [{**u, "doc_id": r["id"], "structure": kind} for u in units]})
        last = rows[-1]
        for p in merge_versions(versions):
            out.append({"source": "bsv_vollzug", "doc": last_name, "doc_type": last["doc_type"],
                        "area": last["area"], "folder": last["folder_name"], "title": last["title"], "lang": lang, **p,
                        "licence": "BSV, INTERNAL USE ONLY"})
    print(f"bsv_vollzug document versions by split: {dict(kinds)}")
    return out


def build_simple(source: str, name_of, licence: str, **split) -> list[dict]:
    """Sources with one version per document (OAK BV, leaflets): split each text file."""
    out, kinds = [], defaultdict(int)
    for f in sorted(glob.glob(str(TEXT / source / "**/*.json"), recursive=True)):
        doc = json.loads(Path(f).read_text())
        if not doc.get("pages"):
            continue
        name = name_of(doc)
        units, kind = doc_units(doc, name, **split)
        kinds[kind] += 1
        for u in units:
            u.pop("key")
            out.append({"source": source, "doc": name, "doc_type": doc["doc_type"], "title": doc["title"],
                        "lang": doc["lang"], **u, "doc_id": doc["id"], "structure": kind,
                        "valid_from": none(doc.get("valid_from")) or none(doc.get("date_published")),
                        "valid_to": none(doc.get("valid_to")), "versions": 1, "licence": licence})
    print(f"{source} documents by split: {dict(kinds)}")
    return out


def leaflet_name(doc: dict) -> str:
    return "Merkblatt " + doc["title"].split(" - ")[0].strip()


def leaflet_ref(p: dict) -> dict:
    # leaflet sections are numbered questions: "Merkblatt 6.11, Ziff. 2"
    if p["structure"] == "rz":
        p["ref"] = re.sub(r"^Rz (\S+) (.*)$", r"\2, Ziff. \1", p["ref"])
    return p


def oak_name(doc: dict) -> str:
    m = re.search(r"\b([WM])\s*[–-]\s*(\d{2})/(\d{4})", doc["title"])
    return f"OAK BV {m.group(1)}-{m.group(2)}/{m.group(3)}" if m else "OAK BV " + doc["title"][:50]


def write(source: str, passages: list[dict]):
    for n, p in enumerate(passages):
        p["id"] = f"{source}:{n}"
    lines = [json.dumps(p, ensure_ascii=False) for p in passages]
    assert all(json.loads(l)["text"] for l in lines)  # validate before writing
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{source}.jsonl").write_text("\n".join(lines) + "\n")
    by_lang = defaultdict(int)
    for p in passages:
        by_lang[p["lang"]] += 1
    print(f"{source}: {len(passages)} passages {dict(by_lang)} -> {(OUT / f'{source}.jsonl').relative_to(ROOT)}")


def main(sources: list[str]):
    for s in sources:
        if s == "fedlex":
            ps = build_fedlex()
        elif s == "bsv_vollzug":
            ps = build_bsv_vollzug()
        elif s == "oak_bv":
            ps = build_simple("oak_bv", oak_name, "OAK BV, INTERNAL USE ONLY", min_rz=3)
        elif s == "ahv_iv_merkblaetter":
            ps = [leaflet_ref(p) for p in build_simple("ahv_iv_merkblaetter", leaflet_name,
                                                       "Informationsstelle AHV/IV, INTERNAL USE ONLY, never republish",
                                                       min_rz=3, max_jump=5, decimals=False)]
        else:
            raise SystemExit(f"unknown source {s}")
        write(s, ps)


def show(source: str, ref: str, lang: str = "de"):
    for l in open(OUT / f"{source}.jsonl"):
        p = json.loads(l)
        if ref in p["ref"] and p["lang"] == lang:
            print(f"--- {p['ref']} [{p['valid_from']} – {p['valid_to']}] {p.get('heading') or ''}\n{p['text'][:1500]}\n")


if __name__ == "__main__":
    if sys.argv[1:2] == ["show"]:
        show(*sys.argv[2:])
    else:
        main(sys.argv[1:] or ALL)
