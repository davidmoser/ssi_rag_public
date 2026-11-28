"""Informationsstelle AHV/IV leaflets (Merkblätter / Mémentos / Opuscoli), www.ahv-iv.ch.

The index page per language links its category pages (all links below the index path); each category page lists leaflets as
<a class="co-document-content" href="/p/<nr>.<d|f|i>"> <b> <nr> - <title> </b> ... Letzte Änderung: <date> | PDF | <size>.
Only current versions are online (plus the "annual changes" series). robots.txt disallows /sitemap, so no sitemap.

LICENCE: all rights reserved by the Informationsstelle AHV/IV ("Auch auszugsweiser Abdruck ist nur mit schriftlicher
Einwilligung ... erlaubt"). INTERNAL USE ONLY. NEVER REPUBLISH.

Usage:
    uv run collectors/ahv_iv_merkblaetter.py plan    # -> meta/ahv_iv_merkblaetter_plan.jsonl
    uv run collectors/ahv_iv_merkblaetter.py fetch
"""
import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).parent))
from common import META, RAW, ROOT, Manifest, PoliteSession, get_logger, now_iso, sha256_bytes

SOURCE = "ahv_iv_merkblaetter"
BASE = "https://www.ahv-iv.ch"
PLAN = META / "ahv_iv_merkblaetter_plan.jsonl"
INDEX = {"de": "/de/Merkblätter", "fr": "/fr/Mémentos", "it": "/it/Opuscoli"}
LICENCE = ("ALL RIGHTS RESERVED by Informationsstelle AHV/IV; reproduction only with prior written consent "
           "(ahv-iv.ch/de/Impressum). INTERNAL USE ONLY - NEVER REPUBLISH.")
DOC = re.compile(r'<a class="co-document-content"[^>]*href="(/p/[^"]+)"[^>]*>\s*<div class="co-document-main">\s*<b>\s*(.*?)\s*</b>'
                 r'\s*<p class="co-document-infos">(.*?)</p>', re.S)
log = get_logger(SOURCE)
http = PoliteSession()


def clean(s: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()


def cmd_plan():
    rows = {}
    for lang, path in INDEX.items():
        t = http.get(BASE + quote(path)).text
        cats = []
        for m in re.finditer(r'<a\s+href="(https://www\.ahv-iv\.ch/[^"]+)"', t):
            u = html.unescape(m.group(1))
            if u.startswith(BASE + path + "/") and u not in cats:
                cats.append(u)
        log.info(f"{lang}: {len(cats)} categories")
        for cat in cats:
            c = http.get(BASE + quote(cat.removeprefix(BASE))).text
            docs = DOC.findall(c)
            for href, head, infos in docs:
                head, infos = clean(head), clean(infos)
                nr = re.match(r"([\d.]+[a-z]?)\s*-\s*", head)
                changed = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", infos)
                rid = f"{SOURCE}:{href.removeprefix('/p/')}"
                rows.setdefault(rid, {
                    "id": rid, "nr": nr.group(1) if nr else None, "lang": lang, "category": cat.rsplit("/", 1)[-1],
                    "title": head, "date_published": f"{changed.group(3)}-{changed.group(2)}-{changed.group(1)}" if changed else None,
                    "infos": infos, "url": BASE + href,
                })
            log.info(f"{lang} {cat.rsplit('/', 1)[-1]:<45} leaflets={len(docs)}")
    with open(PLAN, "w") as fh:
        for r in rows.values():
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    by_lang = {l: sum(1 for r in rows.values() if r["lang"] == l) for l in INDEX}
    nrs = {l: {r["nr"] for r in rows.values() if r["lang"] == l} for l in INDEX}
    log.info(f"plan written: {len(rows)} files {by_lang} -> {PLAN.relative_to(ROOT)}")
    for l in ("fr", "it"):
        if nrs["de"] - nrs[l]:
            log.info(f"leaflets in de but not {l}: {sorted(nrs['de'] - nrs[l])}")
        if nrs[l] - nrs["de"]:
            log.info(f"leaflets in {l} but not de: {sorted(nrs[l] - nrs['de'])}")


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
        ext = ".pdf" if resp.content[:4] == b"%PDF" else ".bin"
        path = RAW / SOURCE / r["lang"] / f"{r['url'].rsplit('/', 1)[-1]}{ext}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(resp.content)
        manifest.add({
            "id": r["id"], "source": SOURCE, "doc_type": "leaflet", "title": r["title"], "lang": r["lang"],
            "url": r["url"], "retrieved_at": now_iso(), "sha256": sha256_bytes(resp.content),
            "path_raw": str(path.relative_to(ROOT)), "path_text": None, "sr_number": None,
            "valid_from": r["date_published"], "valid_to": None, "date_published": r["date_published"],
            "licence_note": LICENCE, "parent_id": f"{SOURCE}:{r['nr']}",
        })
        done += 1
        log.info(f"[{i}/{len(rows)}] {r['lang']} {r['title'][:70]} {len(resp.content) / 1e3:.0f} kB")
    log.info(f"fetch finished: downloaded={done} skipped={skipped} failed={failed}")


if __name__ == "__main__":
    {"plan": cmd_plan, "fetch": cmd_fetch}[sys.argv[1]]()
