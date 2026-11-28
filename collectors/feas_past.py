"""Past FEAS Berufsprüfung series (2017-2024) as retrieval passages for the past-exam RAG (bot/sources/past_exams.py).

The 2025 series is the benchmark and is never read here. For every year and language this script picks the solution
PDF of each subject (file names differ from year to year: "Lösungen", "Antworten", "Solutions", "Réponses", "Q R",
"con soluzioni", ...), writes it as colour-tagged lines with feas_parse.pdf_lines (Q question text, A red official
solution, X ticked line, M mixed) and cuts it into one passage per task ("Aufgabe 3", "Tâche 3", "Compito 3", ...).
Solution PDFs without red text (2017-2019 and some later papers print the solution in black under
"Lösungsvorschlag") are kept as plain layout text (kind "-"); their passages carry `tagged: false`.

Output, text/feas_exams/fachausweis/<lang>/<year>/:
  past_<subject>.txt    tagged lines "<Q|A|X|M> p<page> <text>"
and text/feas_exams/fachausweis/past_passages.jsonl, one passage per line:
  {id, year, lang, subject, task, title, text, tagged, file}
Coverage per year/language/subject (found, scan, missing) is logged to logs/feas_past.log and written to
text/feas_exams/fachausweis/past_index.json.

Usage: uv run --with pdfplumber collectors/feas_past.py
"""
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import ROOT, TEXT, Manifest, get_logger
from feas_parse import HEADER, SCORE_BOX, has_text, pdf_lines

SOURCE = "feas_exams"
YEARS = [str(y) for y in range(2017, 2025)]
log = get_logger("feas_past")

# File-name tokens -> subject; first match in this order wins ("Coordination" before anything else, "AMal" is KV)
SUBJECT_TOKENS = [
    ("koordination", {"koordination", "coordination", "coord", "coordinamento"}),
    ("recht", {"recht", "droit", "diritto"}),
    ("el", {"el", "pc", "ergänzungsleistungen", "prestazioni"}),
    ("soziale_sicherheit", {"sosi", "sécu", "secu", "siso", "sicu", "ss", "sicurezza", "sécurité", "soziale", "sécu"}),
    ("eo_fz", {"eo", "apg", "ipg", "apf", "mse", "amat", "imat"}),
    ("kv", {"kv", "lamal", "amal"}),
    ("ahv", {"ahv", "avs"}),
    ("iv", {"iv", "ai"}),
    ("uv", {"uv", "uvg", "aa", "ainf"}),
    ("bv", {"bv", "bvg", "pp"}),
    ("alv", {"alv", "ac", "aci", "adi", "ad"}),
    ("mv", {"mv", "am"}),
]
SOLUTION = re.compile(r"lösung|loesung|antwort|solution|réponse|reponse|risposte|soluzion|\bQ R\b", re.I)
NOT_SOLUTION = re.compile(r"senza soluzioni|annex|beilage|allegat|tabel|table|calend|kalender", re.I)
TASK_WORD = r"(?:Aufgabe|Tâche|Tache|Compito|Esercizio|Exercice|Question|Domanda|Problema)"
TASK = re.compile(rf"^{TASK_WORD}\s+(\d+)\b\s*[:.]?\s*(.*)$", re.I)
CONTINUED = re.compile(r"\((Fortsetzung|suite|continuazione|seguito)\)", re.I)
MAX_PASSAGE = 6000  # characters; longer tasks are split at line boundaries


def subject_of(name: str) -> str | None:
    tokens = set(re.split(r"[^a-zäöüéèàç]+", name.lower()))
    return next((s for s, keys in SUBJECT_TOKENS if tokens & keys), None)


def plain_lines(data: bytes) -> list[tuple[int, str, str]]:
    with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
        tmp.write(data); tmp.flush()
        txt = subprocess.run(["pdftotext", "-layout", tmp.name, "-"], capture_output=True, text=True).stdout
    return [(pno, line.strip(), "-") for pno, page in enumerate(txt.split("\f"), 1) for line in page.splitlines()
            if line.strip() and not HEADER.search(line.strip()) and not SCORE_BOX.match(line.strip())
            and not line.strip().startswith(("Kandidatennummer", "Erzielte Punkte"))]


def passages(lines, meta: dict) -> list[dict]:
    """One passage per task; text before the first task heading goes with the first task (case description)."""
    tasks, intro = [], []
    for p, t, k in lines:
        m = TASK.match(t) if k in "Q-" else None
        if m and not CONTINUED.search(t) and (not tasks or m.group(1) != tasks[-1]["task"]):
            tasks.append({"task": m.group(1), "title": t, "lines": []})
        (tasks[-1]["lines"] if tasks else intro).append(f"{k} {t}" if meta["tagged"] else t)
    if not tasks:
        tasks = [{"task": "0", "title": "", "lines": []}]
    tasks[0]["lines"] = intro + tasks[0]["lines"]
    out, used = [], set()
    for t in tasks:
        chunks, cur = [], []
        for line in t["lines"]:
            if cur and sum(len(x) + 1 for x in cur) + len(line) > MAX_PASSAGE:
                chunks.append(cur); cur = []
            cur.append(line)
        chunks.append(cur)
        for i, c in enumerate(chunks, 1):
            pid = f"feas:fachausweis:{meta['year']}:{meta['lang']}:{meta['subject']}:{t['task']}" + (f"#{i}" if len(chunks) > 1 else "")
            while pid in used:  # a task number printed twice (e.g. a second case with its own numbering)
                pid += "'"
            used.add(pid)
            out.append({"id": pid, **meta, "task": t["task"], "title": t["title"], "text": "\n".join(c)})
    return out


def main():
    manifest = Manifest()
    recs = sorted((r for r in manifest.by_id.values() if r["source"] == SOURCE and r["id"].startswith(f"{SOURCE}:fachausweis/")
                   and (r["date_published"] or "")[:4] in YEARS and not r["id"].endswith("2018-IT_V2.zip")),
                  key=lambda r: r["id"])
    all_passages, index = [], {}
    for rec in recs:
        lang, year = rec["lang"], rec["date_published"][:4]
        outdir = TEXT / SOURCE / "fachausweis" / lang / year
        outdir.mkdir(parents=True, exist_ok=True)
        entry = index.setdefault(f"{lang}/{year}", {"zip": rec["path_raw"], "subjects": {}, "scans": [], "unmatched": []})
        seen = set()
        with zipfile.ZipFile(ROOT / rec["path_raw"]) as z:
            for info in sorted(z.infolist(), key=lambda i: i.filename):
                name = Path(info.filename).name
                if info.is_dir() or not SOLUTION.search(name) or NOT_SOLUTION.search(name):
                    continue
                data = z.read(info)
                if not data.startswith(b"%PDF"):  # some file names lack ".pdf" (it 2018)
                    continue
                digest = hashlib.sha256(data).hexdigest()
                if digest in seen:
                    continue
                seen.add(digest)
                subject = subject_of(name)
                if not subject:
                    entry["unmatched"].append(name)
                    log.warning(f"{lang} {year} {name}: no subject")
                    continue
                if subject in entry["subjects"]:
                    log.info(f"{lang} {year} {subject}: second solution file {name} skipped "
                             f"(kept {entry['subjects'][subject]['file']})")
                    continue
                if not has_text(data):
                    entry["scans"].append(name)
                    log.warning(f"{lang} {year} {name}: no text layer (scan), skipped")
                    continue
                lines = pdf_lines(data)
                red = sum(1 for _, _, k in lines if k != "Q")
                tagged = red >= 5
                if not tagged:
                    lines = plain_lines(data)
                (outdir / f"past_{subject}.txt").write_text(
                    "\n".join(f"{k} p{p:02d} {t}" for p, t, k in lines) + "\n")
                ps = passages(lines, {"year": year, "lang": lang, "subject": subject, "tagged": tagged, "file": name})
                all_passages += ps
                entry["subjects"][subject] = {"file": name, "lines": len(lines), "red_lines": red, "tagged": tagged,
                                              "passages": len(ps)}
                log.info(f"{lang} {year} {subject}: {len(lines)} lines, {red} red, {len(ps)} passages ({name})")
        missing = sorted({s for s, _ in SUBJECT_TOKENS} - set(entry["subjects"]))
        entry["missing"] = missing
        log.info(f"{lang} {year}: {len(entry['subjects'])} subjects, missing {missing}, scans {entry['scans']}")
    ids = [p["id"] for p in all_passages]
    assert len(ids) == len(set(ids)), "duplicate passage ids"
    body = "".join(json.dumps(p, ensure_ascii=False) + "\n" for p in all_passages)
    for line in body.splitlines():
        json.loads(line)
    (TEXT / SOURCE / "fachausweis" / "past_passages.jsonl").write_text(body)
    (TEXT / SOURCE / "fachausweis" / "past_index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1))
    log.info(f"{len(all_passages)} passages written")


if __name__ == "__main__":
    main()
