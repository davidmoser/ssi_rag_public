"""BSV FAQ portal (faq.bsv.admin.ch) and the FAQ pages on www.bsv.admin.ch, as raw HTML (Phase 4, benchmark seed material).

faq.bsv.admin.ch: every de/fr/it URL of the sitemap (Drupal simple_sitemap), English skipped. Pages are stored as served;
the section (first path segment, e.g. alters-und-hinterlassenenversicherung-ahv) goes into the manifest title.
www.bsv.admin.ch: the FAQ pages listed in BSV_PAGES and their fr/it alternates (hreflang links).

Licence: Bund general terms (admin.ch/de/rechtliches); stored for internal use only.

Usage: uv run collectors/bsv_faq.py      # idempotent; skips pages already in the manifest
"""
import html
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(Path(__file__).parent))
from common import RAW, ROOT, Manifest, PoliteSession, get_logger, now_iso, sha256_bytes

LICENCE = "Bund general terms (admin.ch/de/rechtliches); INTERNAL USE ONLY, do not republish."
SITEMAP = "https://faq.bsv.admin.ch/sitemap.xml"
# faq-ahv and faq-invalidenversicherung exist in German only; the general FAQ page in de/fr/it (from /sitemap/<lang>.xml;
# the Nuxt pages carry no hreflang links)
BSV_PAGES = ["https://www.bsv.admin.ch/de/faq-ahv", "https://www.bsv.admin.ch/de/faq-invalidenversicherung",
             "https://www.bsv.admin.ch/de/haeufig-gestellte-fragen", "https://www.bsv.admin.ch/fr/questions-et-reponses",
             "https://www.bsv.admin.ch/it/domande-e-risposte"]
log = get_logger("bsv_faq")
http = PoliteSession()


def save(manifest: Manifest, source: str, url: str, lang: str, title_prefix: str) -> str | None:
    path_part = urlsplit(url).path.strip("/") or lang
    rid = f"{source}:{path_part}"
    if manifest.have(rid):
        return None
    r = http.get(url, timeout=60)
    if r.status_code != 200:
        log.error(f"HTTP {r.status_code} {url}")
        return None
    name = re.sub(r"[^\w.\-/]+", "_", unquote(path_part))[:180]
    path = RAW / source / f"{name}.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(r.content)
    t = re.search(r"<title[^>]*>(.*?)</title>", r.text, re.S | re.I)
    title = html.unescape(re.sub(r"\s+", " ", t.group(1))).strip() if t else path_part
    manifest.add({
        "id": rid, "source": source, "doc_type": "benchmark_seed", "title": f"{title_prefix} | {title}", "lang": lang,
        "url": url, "retrieved_at": now_iso(), "sha256": sha256_bytes(r.content), "path_raw": str(path.relative_to(ROOT)),
        "path_text": None, "sr_number": None, "valid_from": None, "valid_to": None, "date_published": None,
        "licence_note": LICENCE, "parent_id": f"{source}:faq",
    })
    log.info(f"{source} {lang} {len(r.content) / 1e3:.0f} kB {path_part[:110]}")
    return r.text


def main():
    manifest = Manifest()
    locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", http.get(SITEMAP, timeout=60).text)
    urls = sorted({u for u in locs if re.match(r"https://faq\.bsv\.admin\.ch/(de|fr|it)(/|$)", u)})
    log.info(f"faq.bsv.admin.ch: {len(locs)} sitemap URLs, {len(urls)} de/fr/it")
    for i, u in enumerate(urls, 1):
        lang = urlsplit(u).path.strip("/").split("/")[0]
        section = (urlsplit(u).path.strip("/").split("/") + [""])[1] or "home"
        save(manifest, "bsv_faq", u, lang, f"BSV FAQ [{section}]")
        if i % 100 == 0:
            log.info(f"progress {i}/{len(urls)}")
    for u in BSV_PAGES:
        text = save(manifest, "bsv_web", u, urlsplit(u).path.split("/")[1], "BSV website FAQ") or ""
        for tag in re.findall(r"<link[^>]+hreflang=[^>]+>", text):
            lang = re.search(r'hreflang="(\w\w)"', tag)
            href = re.search(r'href="([^"]+)"', tag)
            if lang and href and lang.group(1) in ("fr", "it"):
                alt = href.group(1) if href.group(1).startswith("http") else "https://www.bsv.admin.ch" + href.group(1)
                save(manifest, "bsv_web", alt, lang.group(1), "BSV website FAQ")
    log.info("bsv_faq finished")


if __name__ == "__main__":
    main()
