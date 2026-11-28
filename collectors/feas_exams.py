"""Past exams of the Swiss social insurance professional exams, published by FEAS/FIAS/SVS on www.feas-fias-svs.ch:
Berufsprüfung (eidg. Fachausweis Sozialversicherungs-Fachfrau/-mann) and höhere Fachprüfung (eidg. Diplom).
Each year is one zip with questions, solutions and annexes per subject (AHV, IV, EL, BV, UV, KV, ALV, EO/FZ, MV,
international, law, coordination). Benchmark seed material.

The zips were downloaded by the user in a browser on 2026-10-22 (no account needed; links on the public exam pages).
This script does not download: it moves those zips into raw/feas_exams/<level>/<lang>/ and records them in the
manifest. Files already recorded (same sha256) are skipped.

Usage: uv run collectors/feas_exams.py ~/Downloads/Fachausweis ~/Downloads/Diplom
       uv run collectors/feas_exams.py relabel   # fill in direct file URLs from FILES
       uv run collectors/feas_exams.py fetch     # download files in FILES not recorded yet
       (folders laid out as <Fachausweis|Diplom>/<DE|FR|IT>/<name>.zip)
"""
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import RAW, ROOT, Manifest, PoliteSession, get_logger, now_iso, sha256_bytes, sha256_file

SOURCE = "feas_exams"
LICENCE = "FEAS/FIAS/SVS exam papers (feas-fias-svs.ch); reuse terms not yet read. INTERNAL USE ONLY, do not republish."
LEVELS = {"fachausweis": "Berufsprüfung (eidg. Fachausweis)", "diplom": "Höhere Fachprüfung (eidg. Diplom)"}
UPLOADS = "https://www.feas-fias-svs.ch/wp-content/uploads/sites/6/"
# Direct file URLs, as linked on the exam document pages (2026-10-22): Berufsprüfung
# https://www.feas-fias-svs.ch/{de/,,it/}examen-professionnel|esame-professionale/dates-de-lexamen/ and Diplom
# https://www.feas-fias-svs.ch/de/examen-professionnel/examens/ (the fr/it Diplom pages link no exam series).
FILES = {
    "fachausweis/de": ["2025/05/2017-DE_V2.zip", "2025/05/2018-DE_V2.zip", "2025/05/2019-DE_V2.zip", "2025/05/2020-DE_V2.zip",
                       "2025/05/Prufungsserien-BP-2021.zip", "2025/05/2022-DE_V2.zip", "2025/05/2023-DE_V2.zip",
                       "2026/05/Prufungen-24.zip", "2026/09/Prufungen-2025-2.zip"],
    "fachausweis/fr": ["2025/05/2017-FR_V2.zip", "2025/05/2018-FR_V2.zip", "2025/05/2019-FR_V2.zip", "2025/05/2020-FR_V2.zip",
                       "2025/05/2021-FR_V2.zip", "2025/05/2022-FR_V2.zip", "2025/05/2023-FR_V2.zip",
                       "2026/05/Examen-2024.zip", "2026/09/Examens-2025-2.zip"],
    "fachausweis/it": ["2025/05/2017-IT_V2.zip", "2025/01/2018-IT.zip", "2025/05/2018-IT_V2.zip",
                       "2025/05/2019-IT_V2.zip", "2025/05/2020-IT_V2.zip",
                       "2025/05/2021-IT_V2.zip", "2025/05/2022-IT_V2.zip", "2025/05/2023-IT_V2.zip",
                       "2026/05/Esa-2024.zip", "2026/09/Esame-2025-1-2.zip"],
    # exam rules for the Berufsprüfung: grading scale and exam regulations (linked on the German dates page)
    "fachausweis/de-docs": ["2025/11/BP-2026_Notenschluessel.pdf", "2026/10/Sozialversicherungs-Fachfrau_D_sig_z.pdf"],
    "diplom/de": ["2025/01/2017.zip", "2025/01/2018.zip", "2025/01/2019.zip", "2025/01/2020.zip", "2025/01/2021.zip",
                  "2025/05/2022-DE-DIPL_V2.zip", "2026/02/diplomprufungen-2023-2.zip", "2025/02/2024.zip",
                  "2026/02/diplomprufungen-2025.zip"],
}
KNOWN_URLS = {f"{k}/{p.rsplit('/', 1)[1]}": UPLOADS + p for k, ps in FILES.items() for p in ps}
# Downloaded into the Diplom folder, but it is the Berufsprüfung 2017 series (file names "AHV BP 2017 ..."; same file
# as the 2017-DE_V2.zip link on the Berufsprüfung page).
MISFILED = {("diplom", "de", "2017-DE_V2.zip"): "fachausweis"}
log = get_logger(SOURCE)


def year_of(name: str) -> str | None:
    m = re.search(r"20\d\d", name) or re.search(r"[-_](\d\d)\.zip$", name)
    if not m:
        return None
    return m.group(0) if len(m.group(0)) == 4 else "20" + m.group(1)


def main(folders: list[str]):
    manifest = Manifest()
    known = {r["sha256"] for r in manifest.by_id.values() if r["source"] == SOURCE}
    for folder in map(Path, folders):
        level = folder.name.lower()
        assert level in LEVELS, f"unexpected folder {folder}"
        for src in sorted(folder.glob("*/*.zip")):
            lang = src.parent.name.lower()
            lvl = MISFILED.get((level, lang, src.name), level)
            sha = sha256_file(src)
            if sha in known:
                log.info(f"skip (already recorded) {src}")
                continue
            dest = RAW / SOURCE / lvl / lang / src.name
            assert not dest.exists(), dest
            dest.parent.mkdir(parents=True, exist_ok=True)
            mtime = datetime.fromtimestamp(src.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
            shutil.move(src, dest)
            assert sha256_file(dest) == sha
            year = year_of(src.name)
            key = f"{lvl}/{lang}/{src.name}"
            manifest.add({
                "id": f"{SOURCE}:{key}", "source": SOURCE, "doc_type": "benchmark_seed",
                "title": f"{LEVELS[lvl]} {year or '?'} – exam series (zip: questions, solutions, annexes)",
                "lang": lang, "url": KNOWN_URLS.get(key), "retrieved_at": mtime, "sha256": sha,
                "path_raw": str(dest.relative_to(ROOT)), "path_text": None, "sr_number": None, "valid_from": None,
                "valid_to": None, "date_published": f"{year}-01-01" if year else None, "licence_note": LICENCE,
                "parent_id": f"{SOURCE}:{lvl}:{year or 'unknown'}",
            })
            known.add(sha)
            note = f" (from {level}/, misfiled)" if lvl != level else ""
            log.info(f"moved {src} -> {dest.relative_to(ROOT)}{note} {dest.stat().st_size / 1e6:.1f} MB")
    log.info("feas_exams finished")


def fetch():
    """Download the files in FILES that are not recorded yet (the user's browser downloads cover the rest)."""
    manifest = Manifest()
    http = PoliteSession()
    for key, url in KNOWN_URLS.items():
        rid = f"{SOURCE}:{key}"
        if manifest.have(rid):
            continue
        r = http.get(url, timeout=300)
        if r.status_code != 200 or r.content[:4] not in (b"PK\x03\x04", b"%PDF"):
            log.error(f"{r.status_code} {r.headers.get('Content-Type')} {url}")
            continue
        lvl, lang, name = key.split("/")
        doc = lang.endswith("-docs")
        lang = lang.removesuffix("-docs")
        dest = RAW / SOURCE / lvl / ("docs" if doc else lang) / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(r.content)
        year = year_of(name)
        manifest.add({
            "id": rid, "source": SOURCE, "doc_type": "benchmark_seed",
            "title": f"{LEVELS[lvl]} – exam rules: {name}" if doc else
                     f"{LEVELS[lvl]} {year or '?'} – exam series (zip: questions, solutions, annexes)",
            "lang": lang, "url": url, "retrieved_at": now_iso(), "sha256": sha256_bytes(r.content),
            "path_raw": str(dest.relative_to(ROOT)), "path_text": None, "sr_number": None, "valid_from": None,
            "valid_to": None, "date_published": f"{year}-01-01" if year else None, "licence_note": LICENCE,
            "parent_id": f"{SOURCE}:{lvl}:{year or 'unknown'}",
        })
        log.info(f"fetched {url} -> {dest.relative_to(ROOT)} {len(r.content) / 1e6:.1f} MB")


def relabel():
    """Fill in the url of recorded files from KNOWN_URLS (appends corrected records)."""
    manifest = Manifest()
    for rec in [r for r in manifest.by_id.values() if r["source"] == SOURCE]:
        url = KNOWN_URLS.get(rec["id"].split(":", 1)[1])
        if url and rec["url"] != url:
            manifest.add({**rec, "url": url})
            log.info(f"relabel url {rec['id']} -> {url}")


if __name__ == "__main__":
    cmd = sys.argv[1:]
    relabel() if cmd == ["relabel"] else fetch() if cmd == ["fetch"] else main(cmd)
