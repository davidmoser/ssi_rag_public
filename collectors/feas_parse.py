"""Colour-tagged text of the FEAS Berufsprüfung solution papers (raw/feas_exams/fachausweis/<lang>/*.zip).

The solution PDFs repeat the question paper and print the official solution in red (correct options, "X" ticks,
"Lösungsvorschlag" texts, marking notes). This script writes every line of each solution PDF tagged with its colour:
  Q  black (question paper)    A  red (official solution)    X  black text with a red tick on the same line
     (a tick under a column header such as "Richtig | Falsch" ends with "[[Falsch]]")
  M  mixed line: black text with red parts marked ⟦…⟧ (values in a table row, a reference after a statement)
Lines are rebuilt from word positions so that a red "X" in a table cell joins its row. Running headers, page footers
and score boxes are dropped.

Structuring into question/answer items is done by reading these files (Claude agents, see
collectors/FEAS_ITEMS.md) and checked by collectors/feas_items_check.py; this script does not guess items.

Output per series and language, text/feas_exams/fachausweis/<lang>/<year>/:
  <pdf name>.txt   tagged lines "<Q|A|X> p<page> <text>"
  annex_<pdf>.txt  plain text of annexes (tables) the questions refer to
and benchmark/feas_items/<lang>/<year>/ (versioned, beside the items written from these files):
  index.json       subject -> solution PDF and tagged file; duplicates; solution PDFs without text layer (scans)

Usage: uv run --with pdfplumber collectors/feas_parse.py 2025        # series year; all languages
"""
import hashlib
import io
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import pdfplumber

sys.path.insert(0, str(Path(__file__).parent))
from common import FEAS_ITEMS, RAW, ROOT, TEXT, Manifest, get_logger

SOURCE = "feas_exams"
log = get_logger("feas_parse")

SUBJECTS = [  # (file-name test, subject id); first match wins
    (r"coord", "koordination"), (r"droit|recht|diritto", "recht"), (r"^10a", "el"), (r"^1_", "ahv"), (r"^2_", "iv"),
    (r"^3_", "uv"), (r"^4_", "kv"), (r"^5_", "bv"), (r"^6a", "soziale_sicherheit"), (r"^7_", "alv"),
    (r"^8a", "eo_fz"), (r"^8b", "mv"),
]
SOLUTION = re.compile(r"solution|lösung|losung|soluzion", re.I)
HEADER = re.compile(r"^(Berufsprüfung Sozialversicherungs|Examen professionnel|Esame professionale|Prüfungsteil \d|"
                    r"Branche examinée|Materia d.esame|Ramo d.esame|Kandidatennummer|Numéro du|Numero del|"
                    r"[DFI]\s*-\s*25\s*-|(Seite|Page|Pagina)\s+\d+\s*\(?(von|sur|di)\s+\d+\)?|Erzielte Punkte|"
                    r"Points obtenus|Punti ottenuti)", re.I)
TASK_WORD = r"(?:Aufgabe|Tâche|Tache|Compito|Esercizio|Exercice|Question|Domanda)"
POINTS = r"\((\d+(?:[.,]\d+)?)\s*(?:Punkte?|points?|punti|punto)\)"
TASK = re.compile(rf"^{TASK_WORD}\s+(\d+)\s*[:.]\s*(.*?)\s*(?:{POINTS})?\s*$", re.I)
SUBTASK = re.compile(rf"^{TASK_WORD}\s+(\d+\.\d+)\.?\s*(?:{POINTS})?\s*$", re.I)
CONTINUED = re.compile(r"\((Fortsetzung|suite|continuazione|seguito)\)", re.I)
GLYPH = re.compile(r"[\x00-\x08\x0b-\x1f\uf000-\uf0ff\u25a0-\u25a1\u2610-\u2612]")


def is_red(color) -> bool:
    return isinstance(color, (tuple, list)) and len(color) == 3 and color[0] > 0.6 and color[1] < 0.3 and color[2] < 0.3


TRUTH = re.compile(r"^(Richtig|Falsch|Zutreffend|Nicht zutreffend|Ja|Nein|Vrai|Faux|Juste|Oui|Non|Vero|Falso|"
                   r"Corretto|Sbagliato|Sì|Si|No)$", re.I)
SCORE_BOX = re.compile(r"^(Erzielte Punkte|Nombre de points obtenus|Points obtenus|Punti ottenuti|Punteggio ottenuto|Punto\(i\) ottenuto\(i\))\s*:?$", re.I)


def pdf_lines(data: bytes):
    """[(page, text, kind)], kind: 'Q' black, 'A' red, 'X' black text with a red tick on the same line,
    'M' mixed (red runs marked ⟦…⟧).
    A tick under a column header such as "Richtig | Falsch" is labelled with that column: "... [[Falsch]]".
    Running headers (same text in the top lines of most pages) and score boxes are dropped."""
    pages = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for pno, page in enumerate(pdf.pages, 1):
            words = page.extract_words(extra_attrs=["non_stroking_color"], keep_blank_chars=False, use_text_flow=False)
            lines = []
            for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
                if lines and abs(w["top"] - lines[-1][0]) <= 4:
                    lines[-1][1].append(w)
                else:
                    lines.append([w["top"], [w]])
            out, columns = [], None
            for _, ws in lines:
                ws.sort(key=lambda w: w["x0"])
                ws = [w for w in ws if GLYPH.sub("", w["text"]).strip()]
                if not ws:
                    continue
                red = [w for w in ws if is_red(w["non_stroking_color"])]
                text = " ".join(GLYPH.sub("", w["text"]) for w in ws).strip()
                if not text or HEADER.search(text) or SCORE_BOX.match(text):
                    continue
                if 2 <= len(ws) <= 4 and all(TRUTH.match(w["text"]) for w in ws):
                    columns = [((w["x0"] + w["x1"]) / 2, w["text"]) for w in ws]
                if red and len(red) == len(ws):
                    kind = "A"
                elif red and all(w["text"].strip() in ("X", "x", "✓", "✔") for w in red):
                    kind = "X"
                    text = " ".join(GLYPH.sub("", w["text"]) for w in ws if w not in red).strip()
                    if columns:
                        x = (red[0]["x0"] + red[0]["x1"]) / 2
                        text += f" [[{min(columns, key=lambda c: abs(c[0] - x))[1]}]]"
                elif red:
                    kind = "M"  # mixed: red runs marked ⟦…⟧
                    parts, run = [], []
                    for w in ws:
                        if w in red:
                            run.append(GLYPH.sub("", w["text"]))
                            continue
                        if run:
                            parts.append("⟦" + " ".join(run) + "⟧"); run = []
                        parts.append(GLYPH.sub("", w["text"]))
                    if run:
                        parts.append("⟦" + " ".join(run) + "⟧")
                    text = " ".join(parts).strip()
                else:
                    kind = "Q"
                out.append((pno, text, kind))
            pages.append(out)
    top = [{t for _, t, k in pg[:4] if k == "Q"} for pg in pages]
    counts = {}
    for s in top:
        for t in s:
            counts[t] = counts.get(t, 0) + 1
    running = {t for t, n in counts.items() if n >= 3 and n * 2 >= len(pages) and not TASK.match(t)}
    return [(p, t, k) for pg in pages for (p, t, k) in pg if not (k == "Q" and t in running)]


def has_text(data: bytes) -> bool:
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return any(p.chars for p in pdf.pages)


def main(year: str):
    manifest = Manifest()
    for rec in sorted((r for r in manifest.by_id.values() if r["source"] == SOURCE
                       and r["id"].startswith(f"{SOURCE}:fachausweis/") and (r["date_published"] or "").startswith(year)),
                      key=lambda r: r["id"]):
        if rec["id"].endswith("2018-IT_V2.zip"):
            continue  # same documents as 2018-IT.zip
        lang = rec["lang"]
        outdir = TEXT / SOURCE / "fachausweis" / lang / year
        outdir.mkdir(parents=True, exist_ok=True)
        itemdir = FEAS_ITEMS / lang / year
        itemdir.mkdir(parents=True, exist_ok=True)
        seen, index = set(), {"zip": rec["path_raw"], "subjects": {}, "duplicates": [], "superseded": [], "no_text": [],
                                              "annexes": []}
        with zipfile.ZipFile(ROOT / rec["path_raw"]) as z:
            for info in sorted(z.infolist(), key=lambda i: i.filename):
                name = Path(info.filename).name
                if not name.lower().endswith(".pdf"):
                    continue
                data = z.read(info)
                digest = hashlib.sha256(data).hexdigest()
                if digest in seen:
                    index["duplicates"].append(name)
                    continue
                seen.add(digest)
                if not SOLUTION.search(name):
                    if re.search(r"annex|beilage|tabel|table|allegat", name, re.I):
                        with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
                            tmp.write(data); tmp.flush()
                            txt = subprocess.run(["pdftotext", "-layout", tmp.name, "-"], capture_output=True, text=True).stdout
                        (outdir / f"annex_{Path(name).stem}.txt").write_text(txt)
                        index["annexes"].append(name)
                    continue
                subject = next((s for pat, s in SUBJECTS if re.search(pat, name, re.I)), "unknown")
                prev = index["subjects"].get(subject)
                if prev and prev["date"] >= "%04d-%02d-%02d %02d:%02d" % info.date_time[:5]:
                    index["superseded"].append(name)  # two different solution PDFs for one subject: keep the newer
                    continue
                if prev:
                    index["superseded"].append(prev["file"])
                if not has_text(data):
                    index["no_text"].append(name)
                    log.warning(f"{lang} {year} {name}: no text layer (scan), skipped")
                    continue
                lines = pdf_lines(data)
                tagged = outdir / f"{Path(name).stem}.txt"
                tagged.write_text("\n".join(f"{k} p{p:02d} {t}" for p, t, k in lines) + "\n")
                index["subjects"][subject] = {"file": name, "date": "%04d-%02d-%02d %02d:%02d" % info.date_time[:5],
                                              "tagged": str(tagged.relative_to(ROOT)), "lines": len(lines),
                                              "red_lines": sum(1 for _, _, k in lines if k != "Q")}
                log.info(f"{lang} {year} {subject}: {len(lines)} tagged lines from {name}")
        (itemdir / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1))
        manifest.add({**rec, "path_text": str((itemdir / "index.json").relative_to(ROOT))})
        log.info(f"{lang} {year}: {len(index['subjects'])} subjects, no text: {index['no_text']}, duplicates: {index['duplicates']}")


if __name__ == "__main__":
    main(sys.argv[1])
