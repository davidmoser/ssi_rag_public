"""OAK BV (www.oak-bv.admin.ch): directives (Weisungen), notices (Mitteilungen), reports and other publications.

The site is server-rendered Nuxt. Every page is listed in /sitemap/<lang>.xml; each page lists its files as
<a class="download-item" aria-label="Download <title>. <TYPE>, <size>, <date>" href="/dam/<lang>/sd-web/<id>/<file>">.
Directive pages list all earlier versions ("Erstversion", "Überarbeitete Version | <date>") and information letters.
Pages are paired across languages by kind and number (W-03/2014 = directives-d-03-2014 = ...).

Licence: Bund general terms (oak-bv.admin.ch/de/rechtliches); stored for internal use only.

Usage:
    uv run collectors/oak_bv.py plan    # -> meta/oak_bv_plan.jsonl
    uv run collectors/oak_bv.py fetch
"""
import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).parent))
from common import META, RAW, ROOT, Manifest, PoliteSession, get_logger, now_iso, sha256_bytes

SOURCE = "oak_bv"
BASE = "https://www.oak-bv.admin.ch"
PLAN = META / "oak_bv_plan.jsonl"
LICENCE = ("Bund general terms: reproduction needs prior written consent (oak-bv.admin.ch/de/rechtliches). "
           "INTERNAL USE ONLY, do not republish (Art. 5 URG applicability unconfirmed).")
SKIP = re.compile(r"^(404|500|overview/|newnsb|newsletter|stellenangebote|offres-d-emploi|offerte-di-lavoro|kontakt|contact|"
                  r"contatto|impressum|barrierefreiheit|accessibilit|erklaerung-zur-barrierefreiheit|dichiarazione)")
KIND = [(re.compile(r"^(weisungen|directives|direttive|istruzioni)-\w-(\d\d-\d{4})$"), "W", "directive"),
        (re.compile(r"^(mitteilungen|communications|comunicazioni)-\w-(\d\d-\d{4})$"), "M", "bulletin")]
ITEM = re.compile(r'<a class="download-item" aria-label="([^"]*)"[^>]*?href="([^"]+)"|'
                  r'<a[^>]*?href="([^"]+)"[^>]*class="download-item" aria-label="([^"]*)"')
LABEL = re.compile(r"^Download (.*)\. (\w+), ([\d.,]+ \w?B), (.+)$")
log = get_logger(SOURCE)
http = PoliteSession()


def page_key(slug: str) -> tuple[str, str]:
    """(key, doc_type): W-03-2014 / M-01-2020 for directives and notices, else the German-independent slug."""
    for rx, k, dt in KIND:
        if m := rx.match(slug):
            return f"{k}-{m.group(2)}", dt
    return f"page:{slug}", "bulletin"


def cmd_plan():
    rows, empty = [], []
    for lang in ("de", "fr", "it"):
        sm = http.get(f"{BASE}/sitemap/{lang}.xml").text
        slugs = [u.split(f"/{lang}/", 1)[1] for u in re.findall(r"<loc>([^<]+)</loc>", sm) if f"/{lang}/" in u]
        slugs = [s for s in slugs if not SKIP.match(s)]
        log.info(f"{lang}: {len(slugs)} pages to scan")
        for slug in slugs:
            r = http.get(f"{BASE}/{lang}/{slug}")
            if r.status_code != 200:
                log.error(f"{lang}/{slug}: HTTP {r.status_code}")
                continue
            t = r.text
            title = re.search(r"<h1[^>]*>(.*?)</h1>", t, re.S)
            page_title = html.unescape(re.sub(r"<[^>]+>|\s+", " ", title.group(1))).strip() if title else slug
            key, doc_type = page_key(slug)
            items = []
            for m in ITEM.finditer(t):
                label, href = (m.group(1), m.group(2)) if m.group(1) is not None else (m.group(4), m.group(3))
                label = html.unescape(label)
                if "/dam/" not in href:
                    continue
                lm = LABEL.match(label)
                items.append({"label": lm.group(1) if lm else label, "filetype": lm.group(2).lower() if lm else None,
                              "size": lm.group(3) if lm else None, "file_date": lm.group(4) if lm else None,
                              "url": href if href.startswith("http") else BASE + href})
            seen = set()
            for it in items:
                if it["url"] in seen:
                    continue
                seen.add(it["url"])
                file_id = re.search(r"/sd-web/([^/]+)/", it["url"])
                rows.append({
                    "id": f"{SOURCE}:{lang}/{file_id.group(1) if file_id else unquote(it['url'].rsplit('/', 1)[-1])}",
                    "key": key, "doc_type": doc_type, "lang": lang, "page": f"{lang}/{slug}", "page_title": page_title,
                    "title": it["label"], "filetype": it["filetype"], "size": it["size"], "file_date": it["file_date"],
                    "url": it["url"],
                })
            if not seen:
                empty.append(f"{lang}/{slug}")
            log.info(f"{lang}/{slug:<45} files={len(seen):<3} {page_title[:60]}")
    with open(PLAN, "w") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    by_lang = {l: sum(1 for r in rows if r["lang"] == l) for l in ("de", "fr", "it")}
    keys = {r["key"] for r in rows if not r["key"].startswith("page:")}
    log.info(f"pages without files ({len(empty)}): {', '.join(empty)}")
    log.info(f"plan written: {len(rows)} files {by_lang}; {len(keys)} numbered directives/notices -> {PLAN.relative_to(ROOT)}")


def cmd_fetch():
    manifest = Manifest()
    rows = [json.loads(l) for l in PLAN.read_text().splitlines()]
    log.info(f"fetch: {len(rows)} files planned")
    done = skipped = failed = 0
    for i, r in enumerate(rows, 1):
        if manifest.have(r["id"]):
            skipped += 1
            continue
        try:
            resp = http.get(r["url"])
            resp.raise_for_status()
        except Exception as e:
            failed += 1
            log.error(f"[{i}/{len(rows)}] FAIL {r['id']} {r['url']}: {e}")
            continue
        name = re.sub(r"[^\w.\-]+", "_", unquote(r["url"].rsplit("/", 1)[-1]))
        path = RAW / SOURCE / r["key"].replace("page:", "page_").replace("/", "_") / r["lang"] / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(resp.content)
        date_pub = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", r["title"] or "")
        manifest.add({
            "id": r["id"], "source": SOURCE, "doc_type": r["doc_type"], "title": f"{r['page_title']} | {r['title']}",
            "lang": r["lang"], "url": r["url"], "retrieved_at": now_iso(), "sha256": sha256_bytes(resp.content),
            "path_raw": str(path.relative_to(ROOT)), "path_text": None, "sr_number": None,
            "valid_from": None, "valid_to": None,
            "date_published": f"{date_pub.group(3)}-{date_pub.group(2)}-{date_pub.group(1)}" if date_pub else None,
            "licence_note": LICENCE, "parent_id": f"{SOURCE}:{r['key']}",
        })
        done += 1
        log.info(f"[{i}/{len(rows)}] {r['key']} {r['lang']} {len(resp.content) / 1e3:.0f} kB {r['title'][:70]}")
    log.info(f"fetch finished: downloaded={done} skipped={skipped} failed={failed}")


if __name__ == "__main__":
    {"plan": cmd_plan, "fetch": cmd_fetch}[sys.argv[1]]()
