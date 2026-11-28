"""Text extraction for the Phase 2 guidance sources (BSV Vollzug, OAK BV, AHV/IV leaflets, BSV web archive) and Phase 5 fund documents.

raw/<source>/... -> text/<source>/....json with the manifest metadata, the text per page and regex citations
(collectors/citations.py). PDF via pdftotext; DOCX/XLSX from their XML parts; DOC via LibreOffice (headless).
No structural split yet (e.g. BSV margin numbers "Rz"): that is later work.

Usage: uv run collectors/guidance_parse.py [--force] [source ...]
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).parent))
from citations import find_citations
from common import ROOT, TEXT, Manifest, get_logger

SOURCES = ["bsv_vollzug", "oak_bv", "ahv_iv_merkblaetter", "bsv_web", "fund_docs"]
log = get_logger("guidance_parse")
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def cites(pages: list[str]) -> list[dict]:
    out = []
    for n, page in enumerate(pages, 1):
        flat = re.sub(r"(\w)-\n([a-zäöüéèàç])", r"\1\2", page)
        out += [{**c, "page": n} for c in find_citations(re.sub(r"\s+", " ", flat))]
    return out


def pdf_pages(path: Path) -> list[str]:
    txt = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"], capture_output=True, text=True, check=True).stdout
    return txt.split("\f")[:-1] if txt.endswith("\f") else txt.split("\f")


def docx_pages(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    paras = ["".join(t.text or "" for t in p.iter(W + "t")) for p in root.iter(W + "p")]
    return ["\n".join(paras)]


def xlsx_pages(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            shared = ["".join(t.text or "" for t in si.iter(S + "t")) for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(S + "si")]
        pages = []
        for name in sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)):
            rows = []
            for row in ET.fromstring(z.read(name)).iter(S + "row"):
                cells = []
                for c in row.iter(S + "c"):
                    v = c.find(S + "v")
                    t = c.find(f"{S}is/{S}t")
                    val = shared[int(v.text)] if c.get("t") == "s" and v is not None else (t.text if t is not None else (v.text if v is not None else ""))
                    cells.append(val or "")
                rows.append("\t".join(cells))
            pages.append("\n".join(rows))
    return pages


def doc_pages(path: Path) -> list[str]:
    # The LibreOffice snap cannot see /tmp, so convert in a temp dir inside the project.
    tmp = Path(tempfile.mkdtemp(dir=ROOT / "text"))
    try:
        src = tmp / path.name
        shutil.copy(path, src)
        subprocess.run(["libreoffice", "--headless", "--convert-to", "txt:Text", "--outdir", str(tmp), str(src)],
                       capture_output=True, text=True, check=True, timeout=180)
        return [(tmp / (src.stem + ".txt")).read_text(errors="replace").replace("\x00", "").lstrip("\ufeff")]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def extract(path: Path) -> tuple[str, list[str]]:
    head = path.read_bytes()[:8]
    if head.startswith(b"%PDF"):
        return "pdf_pages", pdf_pages(path)
    if head.startswith(b"PK"):
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
        if "word/document.xml" in names:
            return "docx", docx_pages(path)
        if any(n.startswith("xl/") for n in names):
            return "xlsx_sheets", xlsx_pages(path)
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return "doc", doc_pages(path)
    raise ValueError(f"unknown file type {head!r}")


def main(force: bool, sources: list[str]):
    manifest = Manifest()
    recs = [r for r in manifest.by_id.values() if r["source"] in sources and r["path_raw"]]
    done = failed = skipped = 0
    for i, rec in enumerate(recs, 1):
        raw = ROOT / rec["path_raw"]
        out = TEXT / Path(rec["path_raw"]).relative_to(Path("raw")).with_suffix(".json")
        if rec.get("path_text") and out.exists() and not force:
            skipped += 1
            continue
        try:
            structure, pages = extract(raw)
        except Exception as e:
            failed += 1
            log.error(f"[{i}/{len(recs)}] FAIL {rec['id']} {rec['path_raw']}: {e}")
            continue
        doc = {k: rec[k] for k in ("id", "source", "doc_type", "title", "lang", "valid_from", "valid_to",
                                   "date_published", "url", "sha256", "licence_note")}
        doc |= {"structure": structure, "pages": pages, "citations": cites(pages)}
        chars = sum(len(p.strip()) for p in pages)
        if chars < 200:
            log.warning(f"[{i}/{len(recs)}] little text ({chars} chars, scanned PDF?) {rec['id']}")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(doc, ensure_ascii=False, indent=1))
        manifest.add({**rec, "path_text": str(out.relative_to(ROOT))})
        done += 1
        log.info(f"[{i}/{len(recs)}] {rec['id']} {structure} pages={len(pages)} chars={chars} citations={len(doc['citations'])}")
    log.info(f"parse finished: parsed={done} skipped={skipped} failed={failed}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main("--force" in sys.argv, args or SOURCES)
