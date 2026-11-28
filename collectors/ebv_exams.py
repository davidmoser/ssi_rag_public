"""Past final exams of the federal diploma "Expertin/Experte für berufliche Vorsorge" (Pensionsversicherungsexperte),
published by Verein EBV (SKPE + SAV) on www.expertebv.ch, with their attachments (Phase 4, benchmark seed material).

Every file linked on the archive page /<lang>/ausbildung/Archiv (de, fr, it) is downloaded to raw/ebv_exams/<lang>/.
The exam year comes from the link text. Other material on the site (exam regulations, guidelines, theses) is not
collected (user decision 2026-10-16).

Usage: uv run collectors/ebv_exams.py      # idempotent
"""
import html
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

sys.path.insert(0, str(Path(__file__).parent))
from common import RAW, ROOT, Manifest, PoliteSession, get_logger, now_iso, sha256_bytes

SOURCE = "ebv_exams"
PAGES = {lang: f"https://www.expertebv.ch/{lang}/ausbildung/Archiv" for lang in ("de", "fr", "it")}
LICENCE = "Verein EBV (expertebv.ch); reuse terms not stated. INTERNAL USE ONLY, do not republish."
log = get_logger(SOURCE)
http = PoliteSession()


def main():
    manifest = Manifest()
    for lang, page in PAGES.items():
        t = http.get(page, timeout=60).text
        links = [(urljoin(page, html.unescape(m.group(1))), html.unescape(re.sub(r"<[^>]+>|\s+", " ", m.group(2))).strip())
                 for m in re.finditer(r'<a\b[^>]*?href="([^"]*/downloads/[^"]+)"[^>]*>(.*?)</a>', t, re.S)]
        links = [(u, x) for u, x in dict(links).items() if not re.search(r"HP_20\d\d_Publication", u)]  # next exam's dates
        log.info(f"{lang}: {len(links)} files on {page}")
        for url, text in links:
            name = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
            rid = f"{SOURCE}:{lang}/{name}"
            if manifest.have(rid) or any(r["source"] == SOURCE and r["url"].endswith("/" + urlsplit(url).path.rsplit("/", 1)[-1])
                                         for r in manifest.by_id.values()):
                continue  # the it page links the de/fr files under /it/ (no Italian exams): same file name = same file
            r = http.get(url, timeout=120)
            if r.status_code != 200 or r.content[:4] != b"%PDF":
                log.error(f"{lang} {r.status_code} {r.headers.get('Content-Type')} {url}")
                continue
            path = RAW / SOURCE / lang / re.sub(r"[^\w.\-]+", "_", name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(r.content)
            year = re.search(r"20\d\d", text + name)
            manifest.add({
                "id": rid, "source": SOURCE, "doc_type": "benchmark_seed", "title": f"EBV Abschlussprüfung | {text}",
                "lang": lang, "url": url, "retrieved_at": now_iso(), "sha256": sha256_bytes(r.content),
                "path_raw": str(path.relative_to(ROOT)), "path_text": None, "sr_number": None, "valid_from": None,
                "valid_to": None, "date_published": f"{year.group(0)}-01-01" if year else None, "licence_note": LICENCE,
                "parent_id": f"{SOURCE}:{year.group(0) if year else 'unknown'}",
            })
            log.info(f"{lang} {len(r.content) / 1e3:.0f} kB {text} | {name}")
    log.info("ebv_exams finished")


if __name__ == "__main__":
    main()
