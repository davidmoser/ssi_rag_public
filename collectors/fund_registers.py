"""Registers of occupational pension institutions (Art. 48 BVG, Art. 3 BVV 1) of the regional supervisory authorities.

Each authority publishes its register (registered institutions) and the list of non-registered institutions:
ATIOZ as one HTML page (its segment filter works client-side only: ?segment=... returns the same full page), the others as PDF lists linked from one page.
The list files are found on the pages by pattern, so a re-run picks up new editions (file names carry the date).
The parsed table of all institutions (UID-keyed) goes to text/fund_registers/funds.csv; it is the candidate list
for Phase 5. The registers carry no asset figures.

Licence: published by law (Art. 3 BVV 1); no reuse licence stated. Stored for internal use.

Usage:
    uv run collectors/fund_registers.py plan    # -> meta/fund_registers_plan.jsonl
    uv run collectors/fund_registers.py fetch
    uv run collectors/fund_registers.py parse   # -> text/fund_registers/<file>.json + funds.csv
"""
import csv
import html
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urljoin

sys.path.insert(0, str(Path(__file__).parent))
from common import META, RAW, ROOT, TEXT, Manifest, PoliteSession, get_logger, now_iso, sha256_bytes

SOURCE = "fund_registers"
PLAN = META / "fund_registers_plan.jsonl"
OUT = TEXT / SOURCE
LICENCE = "Published by law (Art. 3 BVV 1); no reuse licence stated. INTERNAL USE."
ATIOZ = "https://www.atioz.ch/de/berufliche-vorsorge/verzeichnis_BVG/"
# authority -> (cantons, page, link pattern on that page)
PDF_PAGES = {
    "BBSA": ("BE FR", "https://www.aufsichtbern.ch/de/vorsorgeeinrichtungen/stiftungsverzeichnisse", r"Verzeichnisse-der-beaufsichtigten-Einrichtungen/.*\.pdf"),
    "ZBSA": ("LU UR SZ OW NW ZG", "https://www.zbsa.ch/verzeichnisse", r"/Verzeichnisse/.*Stiftungsverzeichnis.*\.pdf"),
    "BSABB": ("BS BL", "https://www.bsabb.ch/vorsorgeeinrichtungen/verzeichnis", r"/Verzeichnisse/.*\.pdf"),
    "As-So": ("VD VS NE JU", "https://www.as-so.ch/de/berufliche-vorsorge/verzeichnis-der-beaufsichtigten-einrichtungen", r"PP_REP_(registre|liste).*\.pdf"),
    "BVSA": ("AG SO", "https://www.bvsa.ch/vorsorgeeinrichtungen/bvg-registrierte-einrichtungen", r"/bvsa-general/\d\d-\d\d-\d\d-(AG|SO)\.pdf"),
    "BVSA-n": ("AG SO", "https://www.bvsa.ch/vorsorgeeinrichtungen/ausserobligatorische-vorsorgeeinrichtungen", r"/bvsa-general/\d\d-\d\d-\d\d-N\w+\.pdf"),
    "ASFIP": ("GE", "https://www.asfip-ge.ch/publications-et-communications/repertoire-des-institutions-de-prevoyance-surveillees-art-3-opp1/", r"Repertoire_IP_.*\.pdf"),
}
UID = re.compile(r"CH[EF][-‐ ]?\d{3}[.\s]?\d{3}[.\s]?\d{3}")  # "CHF-" is a typo in one BVSA list
NAME_KW = re.compile(r"(?i)stiftung|kasse|vorsorge|fonds?\b|fondation|caisse|pr[ée]voyance|previdenza|cassa|fondazione|"
                     r"wohlfahrt|f[üu]rsorge|personal|pension|sammel|institution|fund|assurance|versicherung|\b3a\b")
NOT_NAME = re.compile(r"(?i)aufsichts|mise sous|rechtsform|forme admin|uid|register-nr|dossier|^c/o|typ:|überobligator|"
                      r"postfach|case postale|^\d{4} |strasse|route|rue |weg\b|platz")
TYPE_VALUE = re.compile(r"(?i)stiftung( des (privaten|öffentlichen) rechts)?|genossenschaft|vorsorgeeinrichtung nach fzg|"
                        r"wohlfahrtsfonds/finanzierungsstiftung|öffentlich-rechtliche( vorsorgeeinrichtungen?)?|"
                        r"(sammel|gemeinschafts)einrichtung|freizügigkeitseinrichtung|säule 3a([ -]?(einrichtung|stiftung))?|vorsorgeeinrichtungen?|fondation|ip ?dp")
log = get_logger(SOURCE)
http = PoliteSession()


def cmd_plan():
    rows = [{"id": f"{SOURCE}:ATIOZ/all", "authority": "ATIOZ", "cantons": "ZH GL SH AR AI SG GR TG TI", "registered": None,
             "lang": "de", "title": "ATIOZ Verzeichnis der beaufsichtigten Einrichtungen (alle)", "url": ATIOZ, "page": ATIOZ}]
    for auth, (cantons, page, pat) in PDF_PAGES.items():
        t = http.get(page).text
        found = []
        for m in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', t, re.S):
            url = urljoin(page, html.unescape(m.group(1)))
            if re.search(pat, url) and url not in [f["url"] for f in found]:
                label = html.unescape(re.sub(r"<[^>]+>|\s+", " ", m.group(2))).strip()
                name = unquote(url.split("?")[0].rsplit("/", 1)[-1])
                nonreg = bool(re.search(r"nicht|non|liste|N(AG|SO)", name + " " + label, re.I)) or auth == "BVSA-n"
                found.append({"id": f"{SOURCE}:{auth.removesuffix('-n')}/{name}", "authority": auth.removesuffix("-n"),
                              "cantons": cantons, "registered": not nonreg, "lang": "fr" if auth in ("ASFIP",) else "de",
                              "title": label or name, "url": url, "page": page})
        log.info(f"{auth:<7} {len(found)} files: {', '.join(f['url'].split('?')[0].rsplit('/', 1)[-1] for f in found)}")
        if not found:
            log.error(f"{auth}: no register file found on {page}")
        rows += found
    with open(PLAN, "w") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    log.info(f"plan written: {len(rows)} files -> {PLAN.relative_to(ROOT)}")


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
        name = r["id"].split("/", 1)[1] + (".html" if r["authority"] == "ATIOZ" else "")
        path = RAW / SOURCE / r["authority"] / re.sub(r"[^\w.\-]+", "_", name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(resp.content)
        d = re.search(r"(\d{1,2})[.\-_](\d{1,2})[.\-_](20\d\d)|(20\d\d)(\d\d)(\d\d)|(\d\d)-(\d\d)-(\d\d)-", name)
        date = None
        if d and d.group(1):
            date = f"{d.group(3)}-{int(d.group(2)):02d}-{int(d.group(1)):02d}"
        elif d and d.group(4):
            date = f"{d.group(4)}-{d.group(5)}-{d.group(6)}"
        elif d and d.group(7):
            date = f"20{d.group(7)}-{d.group(8)}-{d.group(9)}"
        manifest.add({
            "id": r["id"], "source": SOURCE, "doc_type": "fund_register", "title": r["title"], "lang": r["lang"],
            "url": r["url"], "retrieved_at": now_iso(), "sha256": sha256_bytes(resp.content),
            "path_raw": str(path.relative_to(ROOT)), "path_text": None, "sr_number": "831.40",
            "valid_from": date, "valid_to": None, "date_published": date, "licence_note": LICENCE,
            "parent_id": f"{SOURCE}:{r['authority']}",
        })
        done += 1
        log.info(f"[{i}/{len(rows)}] {r['authority']} {len(resp.content) / 1e3:.0f} kB {r['title'][:80]}")
    log.info(f"fetch finished: downloaded={done} skipped={skipped} failed={failed}")


def clean(s: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<br\s*/?>", ", ", s))).strip(" ,")


def parse_atioz(text: str) -> list[dict]:
    out = []
    for block in text.split('<div class="foundation">')[1:]:
        f = {k: re.search(rf'foundation__item--{k}[^>]*>(.*?)</(?:h4|p)>', block, re.S) for k in
             ("name", "address", "uid", "supervisionAssumption", "registered")}
        get = lambda k: clean(f[k].group(1)) if f[k] else ""
        out.append({"name": get("name"), "address": get("address"), "uid": get("uid").removeprefix("Nummer: "),
                    "registered": get("registered").endswith("Ja"), "since": get("supervisionAssumption").split(": ")[-1]})
    return out


def parse_pdf_lines(path: Path) -> tuple[list[str], list[dict]]:
    """Text per page, plus one entry per UID. Layouts differ per authority (tables or blocks), so the name is the
    nearest column fragment within +-4 lines that looks like an institution name (heuristic; multi-line names may be cut)."""
    txt = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"], capture_output=True, text=True, check=True).stdout
    pages = txt.split("\f")
    lines = txt.splitlines()
    frags = [[f.strip() for f in re.split(r"\s{2,}", UID.sub("  ", l)) if f.strip()] for l in lines]
    entries = []
    for i, line in enumerate(lines):
        for m in UID.finditer(line):
            uid = re.sub(r"\D", "", m.group(0))
            best = None
            for off in sorted(range(-4, 5), key=lambda o: (abs(o), o > 0)):
                j = i + off
                if 0 <= j < len(lines):
                    cand = [f for f in frags[j] if NAME_KW.search(f) and not NOT_NAME.search(f) and len(f) > 5
                            and not TYPE_VALUE.fullmatch(f)]
                    if cand:
                        best = max(cand, key=len)
                        break
            entries.append({"name": best, "uid": f"CHE-{uid[:3]}.{uid[3:6]}.{uid[6:]}", "address": None})
    if not entries:  # ASFIP lists have no UID: key by register number (GE-0046 / NGE-0090), name on the next line
        for i, line in enumerate(lines):
            if m := re.match(r"^\s*[A-Z]{2}\s+(N?[A-Z]{2}-\d{4})\s*$", line):
                nxt = next((frags[j][0] for j in range(i + 1, min(i + 4, len(lines))) if frags[j]), None)
                entries.append({"name": nxt, "uid": m.group(1), "address": None})
    return pages, entries


def cmd_parse():
    manifest = Manifest()
    recs = [r for r in manifest.by_id.values() if r["source"] == SOURCE]
    plan = {json.loads(l)["id"]: json.loads(l) for l in PLAN.read_text().splitlines()}
    funds: dict[str, dict] = {}
    segments: dict[str, set] = {}
    OUT.mkdir(parents=True, exist_ok=True)
    for rec in sorted(recs, key=lambda r: r["id"]):
        if "segment-" in rec["id"]:  # 2026-10-15 fetches with ?segment=: identical to ATIOZ/all, not parsed
            continue
        p = plan.get(rec["id"], {})
        raw = ROOT / rec["path_raw"]
        if p.get("authority") == "ATIOZ":
            entries = parse_atioz(raw.read_text())
            pages = []
            seg = None
        else:
            pages, entries = parse_pdf_lines(raw)
            seg = None
            for e in entries:
                e["registered"] = p.get("registered")
        out = OUT / Path(rec["path_raw"]).relative_to(Path("raw") / SOURCE).with_suffix(".json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({k: rec[k] for k in ("id", "source", "doc_type", "title", "lang", "url", "sha256",
                                                        "date_published", "licence_note")}
                                  | {"structure": "register_entries", "pages": pages, "entries": entries},
                                  ensure_ascii=False, indent=1))
        manifest.add({**rec, "path_text": str(out.relative_to(ROOT))})
        for e in entries:
            if seg:
                segments.setdefault(e["uid"], set()).add(seg)
                continue
            funds.setdefault(e["uid"], {"uid": e["uid"], "name": e["name"], "address": e["address"],
                                        "authority": p.get("authority"), "cantons": p.get("cantons"),
                                        "registered": e.get("registered"), "register_file": rec["id"]})
        log.info(f"{rec['id']:<75} entries={len(entries)}")
    for uid, segs in segments.items():
        if uid in funds:
            funds[uid]["atioz_segment"] = " ".join(sorted(segs))
    with open(OUT / "funds.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, ["uid", "name", "address", "authority", "cantons", "registered", "atioz_segment", "register_file"])
        w.writeheader()
        w.writerows(sorted(funds.values(), key=lambda f: (f["authority"] or "", f["name"] or "")))
    by = {}
    for f in funds.values():
        k = (f["authority"], f["registered"])
        by[k] = by.get(k, 0) + 1
    log.info(f"funds table: {len(funds)} institutions -> {(OUT / 'funds.csv').relative_to(ROOT)}; "
             + ", ".join(f"{a} {'reg' if r else 'non-reg'}={n}" for (a, r), n in sorted(by.items(), key=str)))


if __name__ == "__main__":
    {"plan": cmd_plan, "fetch": cmd_fetch, "parse": cmd_parse}[sys.argv[1]]()
