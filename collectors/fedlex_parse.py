"""Derive text/fedlex/... from raw/fedlex/...: article-level JSON for every downloaded consolidation.

XML (Akoma Ntoso): exact structure (part/title/chapter/section path, article, paragraphs, items),
footnote provenance (amending act in AS = eli/oc, dispatch in BBl = eli/fga) and regex citations.
PDF-A (older consolidations): pdftotext, then a heuristic split on article headings.

Usage: uv run collectors/fedlex_parse.py [--force | --acts]   # --force re-parses everything, --acts all act files (not dispatches)
"""
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from citations import find_citations
from common import ROOT, TEXT, Manifest, get_logger

SOURCE = "fedlex"
A = "{http://docs.oasis-open.org/legaldocml/ns/akn/3.0}"
CONTAINERS = {"book", "part", "title", "chapter", "section", "subsection", "level", "transitional"}
BLOCKS = {A + t for t in ("p", "num", "heading", "item", "paragraph", "content", "blockList", "listIntroduction",
                          "listWrapUp", "td", "th", "tr", "br", "intro", "wrapUp", "subheading")}
log = get_logger(SOURCE + "_parse")


def text_of(el, skip_notes=True) -> str:
    """Element text without footnotes, whitespace-normalised."""
    parts = []

    def walk(e):
        if skip_notes and e.tag == A + "authorialNote":
            if e.tail:
                parts.append(e.tail)
            return
        sep = " " if e.tag in BLOCKS else ""
        parts.append(sep)
        if e.text:
            parts.append(e.text)
        for c in e:
            walk(c)
        parts.append(sep)
        if e.tail:
            parts.append(e.tail)

    if el.text:
        parts.append(el.text)
    for c in el:
        walk(c)
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def notes_of(el) -> list[dict]:
    out = []
    for n in el.iter(A + "authorialNote"):
        refs = []
        for r in n.iter(A + "ref"):
            href = r.get("href", "")
            kind = "as" if "/eli/oc/" in href else "bbl" if "/eli/fga/" in href else "sr" if "legal-taxonomy" in href else "other"
            refs.append({"kind": kind, "href": href, "text": text_of(r, False)})
        out.append({"text": text_of(n, False), "refs": refs})
    return out


def parse_xml(path: Path) -> dict:
    root = ET.parse(path).getroot()
    articles = []

    def walk(el, crumbs):
        tag = el.tag.removeprefix(A)
        if tag in CONTAINERS:
            num = el.find(A + "num")
            head = el.find(A + "heading")
            label = " ".join(x for x in (text_of(num) if num is not None else "", text_of(head) if head is not None else "") if x)
            crumbs = crumbs + [{"type": tag, "eId": el.get("eId"), "label": label}]
        if tag == "article":
            num = el.find(A + "num")
            head = el.find(A + "heading")
            paras = []
            for p in el.findall(A + "paragraph"):
                pn = p.find(A + "num")
                items = [{"eId": it.get("eId"), "num": text_of(it.find(A + "num")) if it.find(A + "num") is not None else None,
                          "text": text_of(it)} for it in p.iter(A + "item")]
                ptext = re.sub(r"\s+", " ", " ".join(text_of(c) for c in p if c.tag != A + "num")).strip()
                paras.append({"eId": p.get("eId"), "num": text_of(pn) if pn is not None else None,
                              "text": ptext, "items": items})
            body = " ".join(text_of(c) for c in el if c.tag not in (A + "num", A + "heading"))
            body = re.sub(r"\s+", " ", body).strip()
            articles.append({
                "eId": el.get("eId"),
                "num": text_of(num) if num is not None else None,
                "heading": text_of(head) if head is not None else None,
                "path": crumbs,
                "paragraphs": paras,
                "text": body,
                "notes": notes_of(el),
                "citations": find_citations(body),
            })
            return
        for c in el:
            walk(c, crumbs)

    body = root.find(f".//{A}body")
    walk(body if body is not None else root, [])
    # annexes (<doc name="annex">: lists and tables such as UVV Anhang 3 or the GgV-EDI list), one entry each
    for n, doc in enumerate((d for d in root.iter(A + "doc") if d.get("name") == "annex"), 1):
        pre, main = doc.find(A + "preface"), doc.find(A + "mainBody")
        label = re.sub(r"\s+", " ", text_of(pre)).strip() if pre is not None else ""
        m = re.match(r"(Anhang|Anhänge|Annexe|Allegato|Annex)\s*(\d+[a-z]?|[IVX]+)?\b", label)
        num = " ".join(x for x in m.groups() if x) if m else f"Anhang {n}"
        text = re.sub(r"\s+", " ", text_of(main)).strip() if main is not None else ""
        if text:
            articles.append({"eId": doc.get("eId") or f"annex_{n}", "num": num, "heading": label[len(num):].strip() or None,
                             "path": [], "paragraphs": [], "text": text, "notes": notes_of(doc),
                             "citations": find_citations(text), "annex": True})
    preface = root.find(f".//{A}preface")
    return {"structure": "akn", "preface": text_of(preface) if preface is not None else None, "articles": articles}


ART_HEAD = re.compile(r"^\s*(?:Art\.|Article|Articolo|Art)\s*(\d+(?:\s?(?:bis|ter|quater|quinquies|sexies|septies|octies|novies|decies)"
                      r"|[a-z](?![a-z]))?)(?=\d|\b)(.*)$")  # a fused footnote number may follow ("Art. 28a162")


def parse_pdf(path: Path) -> dict:
    txt = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
                         capture_output=True, text=True, check=True).stdout
    lines = txt.splitlines()
    # Running headers/footers: short lines that repeat many times (page numbers normalised away).
    norm = lambda l: re.sub(r"\s+", " ", re.sub(r"\d+", "#", l.strip()))
    counts = {}
    for l in lines:
        if l.strip():
            counts[norm(l)] = counts.get(norm(l), 0) + 1
    min_repeats = max(5, (txt.count("\f") + 1) // 3)
    keep = re.compile(r"aufgehoben|abrogé|abrogato|abrogata", re.I)
    lines = [l for l in lines if not (l.strip() and counts[norm(l)] >= min_repeats and len(norm(l)) < 80
                                      and not ART_HEAD.match(l) and not keep.search(l))]
    articles, cur, prev = [], None, 0
    for line in lines:
        m = ART_HEAD.match(line)
        if m:
            if cur:
                articles.append(cur)
            num, heading = m.group(1).replace(" ", ""), m.group(2)
            # A footnote number printed right after the article number fuses with it ("Art. 28160" = Art. 28 +
            # footnote 160): keep the shortest prefix (dropping at most 3 digits) that does not fall below the
            # previous article; "Art. 28a162" leaves the footnote at the start of the heading.
            digits = re.match(r"\d+", num).group(0)
            if digits == num and len(digits) > 1:
                for k in range(max(1, len(digits) - 3), len(digits) + 1):
                    if int(digits[:k]) >= prev:
                        num = digits[:k]
                        break
            heading = re.sub(r"^\d{1,3}\b\s*", "", heading.strip()) if num[-1].isalpha() else heading
            prev = int(re.match(r"\d+", num).group(0))
            cur = {"num": f"Art. {num}", "heading": heading.strip() or None, "lines": []}
        elif cur is not None:
            cur["lines"].append(line)
    if cur:
        articles.append(cur)
    out = []
    for a in articles:
        body = re.sub(r"(\w)-\s*\n\s*([a-zäöüéèàç])", r"\1\2", "\n".join(l.strip() for l in a.pop("lines")))
        body = re.sub(r"\s+", " ", body).strip()
        out.append({**a, "text": body, "citations": find_citations(body)})
    return {"structure": "pdf_heuristic", "full_text": txt, "articles": out}


def parse_dispatch_xml(path: Path) -> dict:
    """Newer dispatches (2022+) as Akoma Ntoso: one section per <level>, with its own text and citations."""
    root = ET.parse(path).getroot()
    sections, citations = [], []

    def walk(el, crumbs):
        for lv in el.findall(A + "level"):
            num, head = lv.find(A + "num"), lv.find(A + "heading")
            label = " ".join(x for x in (text_of(num) if num is not None else "",
                                         text_of(head) if head is not None else "") if x)
            own = " ".join(text_of(c) for c in lv if c.tag not in (A + "num", A + "heading", A + "level"))
            own = re.sub(r"\s+", " ", own).strip()
            cits = find_citations(own)
            sections.append({"eId": lv.get("eId"), "label": label, "path": crumbs, "text": own,
                             "notes": notes_of(lv), "citations": cits})
            citations.extend({**c, "section": lv.get("eId")} for c in cits)
            walk(lv, crumbs + [label])

    body = next((b for b in (root.find(f".//{A}body"), root.find(f".//{A}mainBody")) if b is not None), root)
    walk(body, [])
    # Paragraphs outside any level (e.g. the salutation) go into a leading section.
    loose = " ".join(text_of(c) for c in body if c.tag != A + "level")
    if loose.strip():
        sections.insert(0, {"eId": None, "label": "", "path": [], "text": re.sub(r"\s+", " ", loose).strip(),
                            "notes": [], "citations": find_citations(loose)})
    return {"structure": "dispatch_akn", "sections": sections, "articles": [], "citations": citations}


def parse_dispatch(path: Path) -> dict:
    """Dispatches are prose: keep full text (per page) and all citations, no article split."""
    txt = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"],
                         capture_output=True, text=True, check=True).stdout
    pages = txt.split("\f")
    citations = []
    for n, page in enumerate(pages, 1):
        flat = re.sub(r"(\w)-\n([a-zäöüéèàç])", r"\1\2", page)
        citations += [{**c, "page": n} for c in find_citations(re.sub(r"\s+", " ", flat))]
    return {"structure": "dispatch_text", "pages": pages, "articles": [], "citations": citations}


def main(force: bool = False, acts: bool = False):
    """acts: re-parse all act consolidations, not the dispatches (after a change to parse_xml / parse_pdf)."""
    manifest = Manifest()
    recs = [r for r in manifest.by_id.values() if r["source"] == SOURCE and r["path_raw"]]
    if acts:
        force = True
        recs = [r for r in recs if r["doc_type"] != "dispatch"]
    done = failed = skipped = 0
    for i, rec in enumerate(recs, 1):
        raw = ROOT / rec["path_raw"]
        out = TEXT / Path(rec["path_raw"]).relative_to(Path("raw")).with_suffix(".json")
        if rec.get("path_text") and out.exists() and not force:
            skipped += 1
            continue
        try:
            if rec["doc_type"] == "dispatch":
                parsed = parse_dispatch(raw) if raw.suffix == ".pdf" else parse_dispatch_xml(raw) if raw.suffix == ".xml" else None
            else:
                parsed = parse_xml(raw) if raw.suffix == ".xml" else parse_pdf(raw) if raw.suffix == ".pdf" else None
            if parsed is None:
                skipped += 1
                continue
        except Exception as e:
            failed += 1
            log.error(f"[{i}/{len(recs)}] FAIL {rec['id']}: {e}")
            continue
        doc = {k: rec[k] for k in ("id", "doc_type", "sr_number", "title", "lang", "valid_from", "valid_to",
                                   "date_published", "url", "sha256")}
        doc |= parsed
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(doc, ensure_ascii=False, indent=1))
        manifest.add({**rec, "path_text": str(out.relative_to(ROOT))})
        done += 1
        n_cit = sum(len(a["citations"]) for a in parsed["articles"]) + len(parsed.get("citations", []))
        log.info(f"[{i}/{len(recs)}] {rec['id']} {parsed['structure']} articles={len(parsed['articles'])} citations={n_cit}")
    log.info(f"parse finished: parsed={done} skipped={skipped} failed={failed}")


if __name__ == "__main__":
    main(force="--force" in sys.argv, acts="--acts" in sys.argv)
