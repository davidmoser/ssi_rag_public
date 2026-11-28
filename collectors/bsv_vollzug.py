"""BSV Vollzug (sozialversicherungen.admin.ch): directives, circulars, bulletins with all archived versions.

Each folder page (/de/f/<id>) lists its documents with the full version history inline: version number,
change date, document number, size, file type and the languages of that version. Files are downloaded per
version and language via /<lang>/d/<docId>/download?version=<n> (the path prefix selects the language).

Licence: Bund general terms (reproduction needs prior written consent); stored for internal use only.

Usage:
    uv run collectors/bsv_vollzug.py plan    # -> meta/bsv_vollzug_plan.jsonl (+ size estimate from the listed sizes)
    uv run collectors/bsv_vollzug.py fetch
"""
import html
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import META, RAW, ROOT, Manifest, PoliteSession, get_logger, now_iso, sha256_bytes

SOURCE = "bsv_vollzug"
BASE = "https://sozialversicherungen.admin.ch"
PLAN = META / "bsv_vollzug_plan.jsonl"
LICENCE = ("Bund general terms: reproduction needs prior written consent (admin.ch/de/rechtliches). "
           "INTERNAL USE ONLY, do not republish (Art. 5 URG applicability unconfirmed).")
log = get_logger(SOURCE)
http = PoliteSession()

# folder id -> (area, folder name, doc_type). Scope decided 2026-10-15 (see meta/legal_sources.yaml bsv_vollzug).
FOLDERS = {
    5621: ("ahv", "Weisungen Beiträge", "directive"),
    5622: ("ahv", "Weisungen Renten", "directive"),
    5623: ("ahv", "Weisungen Aufsicht und Organisation", "directive"),
    5625: ("ahv", "Weisungen Informationssysteme", "directive"),
    5624: ("ahv", "Weisungen AHV/IV Regress", "directive"),
    5665: ("ahv", "Nachträge Beiträge", "directive"),
    5666: ("ahv", "Nachträge Renten", "directive"),
    5667: ("ahv", "Nachträge Aufsicht und Organisation", "directive"),
    5595: ("ahv", "Mitteilungen", "bulletin"),
    5598: ("ahv", "Kollektive Bewilligungen", "directive"),
    5596: ("ahv", "Rechtsprechung Beiträge", "bulletin"),
    5597: ("ahv", "Andere Dokumente", "directive"),
    5612: ("all", "Rechtsprechung", "bulletin"),
    12384: ("atsg", "Observationen", "directive"),
    5661: ("iv", "Kreisschreiben", "circular"),
    5664: ("iv", "Kreisschreiben (Archiv)", "circular"),
    5662: ("iv", "Rundschreiben", "circular"),
    5663: ("iv", "Rundschreiben (Archiv)", "circular"),
    5659: ("iv", "Kreisschreiben Kollektive Leistungen", "circular"),
    5660: ("iv", "Rundschreiben Kollektive Leistungen", "circular"),
    5637: ("iv", "Weisungen IV Regress", "directive"),
    21287: ("iv", "Informationsschreiben an die Sachverständigen", "circular"),
    5638: ("el", "Weisungen EL", "directive"),
    5639: ("el", "Erläuterungen zu Weisungen EL", "directive"),
    5640: ("el", "Nachträge zu Weisungen", "directive"),
    5587: ("el", "Mitteilungen", "bulletin"),
    17490: ("ul", "Weisungen", "directive"),
    17491: ("ul", "Mitteilungen", "bulletin"),
    5577: ("bv", "Verzeichnisse", "directive"),
    5578: ("bv", "Mitteilungen über die berufliche Vorsorge", "bulletin"),
    5579: ("bv", "Weisungen", "directive"),
    5583: ("bv", "Zusammenstellung", "directive"),
    5616: ("int", "Abkommenstexte", "treaty"),
    5617: ("int", "Beschlüsse", "directive"),
    18186: ("int", "Unterstellung - Entsendung", "directive"),
}

DOC_ROW = re.compile(r"<tr>\s*<td>\s*<div class=\"bsv-document-title-column\">(.*?)(?=<tr>\s*<td>\s*<div class=\"bsv-document-title-column\">|</tbody>\s*</table>\s*<link)", re.S)
VERSION = re.compile(r"<tr id=\"version-\d+-(\d+)\" data-version=\"(\d+)\"[^>]*>(.*?)</tr>", re.S)
DD = lambda label: re.compile(rf"<dt title=\"{label}\">.*?</dt>\s*<dd>(.*?)</dd>", re.S)
LANG = re.compile(r"class='bsv-versions-lang' href='/de/d/\d+(?:\?lang=(\w\w))?'")
# A version's start date: "Stand" (state as of) wins over "Gültig ab" (first entry into force of the document).
STAND = re.compile(r"Stand:?\s*(?:per\s*)?(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4})", re.I)
GUELTIG = re.compile(r"(?:Gültig ab|in Kraft ab|ab)\s*(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4})", re.I)


def clean(s: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()


def de_date(s: str) -> str | None:
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s or "")
    return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}" if m else None


def size_bytes(s: str) -> int:
    m = re.match(r"([\d'.,]+)\s*(kb|mb|gb|b)", s.strip().lower())
    if not m:
        return 0
    n = float(m.group(1).replace("'", "").replace(",", "."))
    return int(n * {"b": 1, "kb": 1e3, "mb": 1e6, "gb": 1e9}[m.group(2)])


def parse_folder(fid: int, page: str) -> list[dict]:
    docs = []
    for m in DOC_ROW.finditer(page):
        block = m.group(1)
        doc_id = re.search(r"/de/d/(\d+)", block)
        if not doc_id:
            continue
        head = re.search(r"<div class=\"hidden-xs\">\s*<strong>(.*?)</strong>.*?</div>\s*<a[^>]*>.*?</a>\s*<div>(.*?)</div>", block, re.S)
        short, title = (clean(head.group(1)), clean(head.group(2))) if head else (None, None)
        versions = []
        for v in VERSION.finditer(block):
            vb = v.group(3)
            langs = sorted({l or "de" for l in LANG.findall(vb)})
            vtitle = clean(re.search(r"<p>(.*?)</p>", vb, re.S).group(1)) if "<p>" in vb else title
            versions.append({
                "version": int(v.group(2)), "title": vtitle, "langs": langs,
                "doc_number": clean(DD("Dokumentennummer").search(vb).group(1)) if DD("Dokumentennummer").search(vb) else None,
                "size": size_bytes(clean(DD("Gr&#246;sse").search(vb).group(1))) if DD("Gr&#246;sse").search(vb) else 0,
                "filetype": clean(DD("Dateityp").search(vb).group(1)).lower() if DD("Dateityp").search(vb) else None,
                "changed": de_date(clean(DD("Ge&#228;ndert").search(vb).group(1))) if DD("Ge&#228;ndert").search(vb) else None,
            })
        if not versions:  # single-version documents may have no inline history table
            langs = sorted({l or "de" for l in LANG.findall(block)})
            changed = re.search(r"<strong>Ge&#228;ndert:</strong>\s*([\d.]+)", block)
            versions.append({"version": None, "title": title, "langs": langs, "doc_number": None, "size": 0,
                             "filetype": None, "changed": de_date(changed.group(1)) if changed else None})
        docs.append({"folder": fid, "doc_id": int(doc_id.group(1)), "short": short, "title": title, "versions": versions})
    return docs


def cmd_plan():
    rows = []
    for fid, (area, name, doc_type) in FOLDERS.items():
        page = http.get(f"{BASE}/de/f/{fid}").text
        caption = re.search(r"<caption>(.*?)</caption>", page)
        docs = parse_folder(fid, page)
        n_files = 0
        for d in docs:
            vs = sorted(d["versions"], key=lambda v: (v["version"] or 0))
            for i, v in enumerate(vs):
                vf = STAND.search(v["title"] or "") or GUELTIG.search(v["title"] or "")
                v["valid_from"] = f"{vf.group(3)}-{int(vf.group(2)):02d}-{int(vf.group(1)):02d}" if vf else None
            # "link" entries are cross-references to documents in other folders (e.g. EL -> AHV Mitteilungen)
            n_links = sum(1 for v in vs if v["filetype"] == "link")
            if n_links:
                log.info(f"  doc {d['doc_id']} {d['short']}: {n_links} link version(s) skipped (cross-reference)")
            vs = [v for v in vs if v["filetype"] != "link"]
            for i, v in enumerate(vs):
                nxt = next((x["valid_from"] for x in vs[i + 1:] if x["valid_from"]), None)
                valid_to = str(date.fromisoformat(nxt) - timedelta(days=1)) if nxt and v["valid_from"] and nxt > v["valid_from"] else None
                for lang in v["langs"]:
                    q = f"?version={v['version']}" if v["version"] else ""
                    rows.append({
                        "id": f"{SOURCE}:{d['doc_id']}/v{v['version'] or 0}/{lang}", "folder": fid, "area": area,
                        "folder_name": name, "doc_type": doc_type, "doc_id": d["doc_id"], "short": d["short"],
                        "title": v["title"], "version": v["version"], "is_latest": v is vs[-1],
                        "doc_number": v["doc_number"], "filetype": v["filetype"], "size": v["size"],
                        "date_published": v["changed"], "valid_from": v["valid_from"], "valid_to": valid_to,
                        "lang": lang, "url": f"{BASE}/{lang}/d/{d['doc_id']}/download{q}",
                    })
                    n_files += 1
        log.info(f"folder {fid:<6} {area:<4} {name:<45} {clean(caption.group(1)) if caption else '?':<14} "
                 f"docs={len(docs):<4} files={n_files}")
    with open(PLAN, "w") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    by_lang = {l: sum(1 for r in rows if r["lang"] == l) for l in ("de", "fr", "it")}
    types = {}
    for r in rows:
        types[r["filetype"]] = types.get(r["filetype"], 0) + 1
    log.info(f"plan written: {len(rows)} files {by_lang} types={types} -> {PLAN.relative_to(ROOT)}")
    log.info(f"ESTIMATED TOTAL {sum(r['size'] for r in rows) / 1e9:.2f} GB (from listed sizes; size is per version, "
             f"not per language)")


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
        cd = resp.headers.get("Content-Disposition", "")
        m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", cd)
        name = Path(m.group(1)).name if m else f"{r['doc_id']}.bin"
        name = re.sub(r"[^\w.\-]+", "_", name)
        stem, ext = (name.rsplit(".", 1) + [""])[:2]
        if len(name) > 120:  # Linux limit is 255 bytes; some BSV titles are longer
            name = f"{stem[:110]}.{ext}" if ext else stem[:120]
        path = RAW / SOURCE / str(r["doc_id"]) / f"v{r['version'] or 0}" / r["lang"] / name
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(resp.content)
        except OSError as e:
            failed += 1
            log.error(f"[{i}/{len(rows)}] FAIL writing {r['id']} -> {path}: {e}")
            continue
        manifest.add({
            "id": r["id"], "source": SOURCE, "doc_type": r["doc_type"], "title": r["title"], "lang": r["lang"],
            "url": r["url"], "retrieved_at": now_iso(), "sha256": sha256_bytes(resp.content),
            "path_raw": str(path.relative_to(ROOT)), "path_text": None, "sr_number": None,
            "valid_from": r["valid_from"], "valid_to": r["valid_to"], "date_published": r["date_published"],
            "licence_note": LICENCE, "parent_id": f"{SOURCE}:{r['doc_id']}",
        })
        done += 1
        log.info(f"[{i}/{len(rows)}] {r['area']} {r['short'] or r['doc_id']} v{r['version']} {r['lang']} "
                 f"{len(resp.content) / 1e3:.0f} kB {(r['title'] or '')[:60]}")
    log.info(f"fetch finished: downloaded={done} skipped={skipped} failed={failed}")


if __name__ == "__main__":
    {"plan": cmd_plan, "fetch": cmd_fetch}[sys.argv[1]]()
