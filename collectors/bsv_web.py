"""BSV website (www.bsv.admin.ch): BV archive page (historical dispatches, ordinance commentaries, reports).

The page is server-rendered Nuxt; its files are listed in the embedded __NUXT_DATA__ JSON as
"<yyyy>/<mm>/<dd>/<uuid>.pdf", followed by the original filename and the display title.
Files are served from backend.bsv.admin.ch/fileservice/sdweb-docs-prod-bsvmigch-files/files/<path>.
(The FAQ pages of this source belong to Phase 4 and are not collected here.)

Licence: Bund general terms; stored for internal use only. The dispatches themselves are official texts (Art. 5 URG).

Usage:
    uv run collectors/bsv_web.py archive-plan    # -> meta/bsv_web_archive_plan.jsonl
    uv run collectors/bsv_web.py archive-fetch
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import META, RAW, ROOT, Manifest, PoliteSession, get_logger, now_iso, sha256_bytes

SOURCE = "bsv_web"
PAGES = {"de": "https://www.bsv.admin.ch/de/archiv-berufliche-vorsorge",
         "fr": "https://www.bsv.admin.ch/fr/archives-prevoyance-professionnelle",
         "it": "https://www.bsv.admin.ch/it/archivio-previdenza-professionale"}
FILES = "https://backend.bsv.admin.ch/fileservice/sdweb-docs-prod-bsvmigch-files/files/"
PLAN = META / "bsv_web_archive_plan.jsonl"
LICENCE = ("Bund general terms (admin.ch/de/rechtliches); INTERNAL USE ONLY, do not republish. "
           "Dispatches and legal texts themselves: Art. 5 URG.")
DISPATCH = re.compile(r"^(Botschaft|Message|Messaggio)", re.I)
STATUTE = re.compile(r"^(bvg|lpp)_\d", re.I)
log = get_logger(SOURCE)
http = PoliteSession()


def cmd_plan():
    rows = []
    for lang, url in PAGES.items():
        t = http.get(url).text
        m = re.search(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', t, re.S)
        data = json.loads(m.group(1)) if m else []
        seen = set()
        for i, v in enumerate(data):
            if not (isinstance(v, str) and re.fullmatch(r"\d{4}/\d{2}/\d{2}/[0-9a-f-]{36}\.\w+", v)) or v in seen:
                continue
            seen.add(v)
            after = [x for x in data[i + 1:i + 4] if isinstance(x, str) and not x.startswith("application/")]
            before = [x for x in data[max(0, i - 3):i] if isinstance(x, str)]
            fname = next((x for x in after if re.search(r"\.\w{3,4}$", x)), None)
            title = next((x for x in after if x != fname and len(x) > 8), None) or fname
            date = next((x[:10] for x in before if re.match(r"\d{4}-\d{2}-\d{2}T", x)), None)
            doc_type = "dispatch" if DISPATCH.match(title or "") else "statute" if STATUTE.match(fname or "") else "bulletin"
            rows.append({"id": f"{SOURCE}:archive/{v.rsplit('/', 1)[-1].split('.')[0]}", "lang": lang, "title": title,
                         "filename": fname, "date_published": date, "doc_type": doc_type, "page": url, "url": FILES + v})
            log.info(f"{lang} {doc_type:<9} {date or '?':<10} {(title or '')[:90]}")
    with open(PLAN, "w") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    log.info(f"plan written: {len(rows)} files {dict((l, sum(r['lang'] == l for r in rows)) for l in PAGES)} -> {PLAN.relative_to(ROOT)}")


def cmd_fetch():
    manifest = Manifest()
    rows = [json.loads(l) for l in PLAN.read_text().splitlines()]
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
        name = re.sub(r"[^\w.\-]+", "_", r["filename"] or r["url"].rsplit("/", 1)[-1])
        path = RAW / SOURCE / "archive_bv" / r["lang"] / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(resp.content)
        manifest.add({
            "id": r["id"], "source": SOURCE, "doc_type": r["doc_type"], "title": r["title"], "lang": r["lang"],
            "url": r["url"], "retrieved_at": now_iso(), "sha256": sha256_bytes(resp.content),
            "path_raw": str(path.relative_to(ROOT)), "path_text": None, "sr_number": None, "valid_from": None,
            "valid_to": None, "date_published": r["date_published"], "licence_note": LICENCE,
            "parent_id": f"{SOURCE}:archive_bv",
        })
        done += 1
        log.info(f"[{i}/{len(rows)}] {r['lang']} {len(resp.content) / 1e6:.1f} MB {(r['title'] or '')[:80]}")
    log.info(f"fetch finished: downloaded={done} skipped={skipped} failed={failed}")


if __name__ == "__main__":
    {"archive-plan": cmd_plan, "archive-fetch": cmd_fetch}[sys.argv[1]]()
