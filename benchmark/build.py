"""Build a frozen question set benchmark/<version>/ from the checked FEAS items of every Berufsprüfung series that has
them (2017-2025; 2025 in de/fr/it, the past papers in German). The exam year is each item's `as_of`; runs pick years
with `-T years=` (benchmark/README.md: 2025 = test, 2017-2024 = development).

Item IDs stay stable across versions; an item
whose content (kind, context, question, options, correct, answer, notes) differs from the previous version gets a
new ID with suffix "-r2" ("-r3", ...), as benchmark/README.md requires. Items absent from the source are retired.
Each item gets its exam weight (`weight`, `weight_source`; see benchmark/weights.py); the build stops if the weights
of an exam paper do not add up to its points.

Reads benchmark/feas_items/<lang>/<year>/items.jsonl (written per FEAS_ITEMS.md, checked by
collectors/feas_items_check.py) and writes:
  benchmark/<version>/items.jsonl     one item per line, stable id, categories, attachments
  benchmark/<version>/attachments/   PNG images the items need (embedded tables, annex tables), named by content hash
(CHANGES.md is written by hand.)

Attachments: images embedded in an item's exam page (e.g. the AHV contribution table of task 2), and the annex tables
handed out with the exam for the tasks that use them (2025: AHV pension tables, EO daily-rate tables, by task; past
papers: files named "Beilage", "Tabelle", "Kalender", for the items of that subject whose question, context or issues
mention a table, annex or calendar). The annexes are rendered as images because their text layer is unusable (OCR
noise, scans).

Refuses to overwrite an existing version.
Usage: uv run benchmark/build.py <version> <previous version>      e.g. uv run benchmark/build.py v1 v0
       (previous version "-": none, for a first build)
"""
import hashlib
import io
import json
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

import pdfplumber

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "collectors"))
from feas_past import subject_of  # noqa: E402
from weights import add_weights  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = None  # set in main
YEARS = [str(y) for y in range(2017, 2026)]
LANGS = ["de", "fr", "it"]

SUBJECT_NAMES = {
    "ahv": "AHV (old-age and survivors' insurance)", "iv": "IV (disability insurance)",
    "el": "EL (supplementary benefits)", "eo_fz": "EO/FZ (income compensation, family allowances)",
    "bv": "BV (occupational pensions)", "uv": "UV (accident insurance)", "alv": "ALV (unemployment insurance)",
    "mv": "MV (military insurance)", "koordination": "coordination of social insurances",
    "recht": "social insurance law (ATSG, procedure)", "soziale_sicherheit": "social security (system, international)",
}
# 2025: annex handed out with the exam -> (subject, tasks that use it). Same task numbers in all languages.
ANNEXES = [
    (re.compile(r"AVS.*(Tables des rentes|Annexe)", re.I), "ahv", {"10"}),
    (re.compile(r"APG.*(Table|Annexe)", re.I), "eo_fz", {"2", "4", "6"}),
]
PAST_ANNEX = re.compile(r"beilage|tabelle|kalender", re.I)  # past papers (German file names)
REFERS = re.compile(r"beilage|tabelle|kalender|anhang|annex|rententabelle", re.I)
MIN_IMAGE_SHARE = 0.03  # embedded images smaller than this share of the page (stamps, logos) are ignored


def save_png(img, attdir: Path) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    data = buf.getvalue()
    name = hashlib.sha256(data).hexdigest()[:16] + ".png"
    (attdir / name).write_bytes(data)
    return f"attachments/{name}"


def zip_for(lang: str, year: str) -> zipfile.ZipFile:
    index = json.loads((ROOT / f"benchmark/feas_items/{lang}/{year}/index.json").read_text())
    return zipfile.ZipFile(ROOT / index["zip"])


def pdf_bytes(zf: zipfile.ZipFile, name: str) -> bytes:
    return zf.read(next(i for i in zf.infolist() if Path(i.filename).name == name))


CONTENT = ("kind", "context", "question", "options", "correct", "answer", "notes")


def main(version: str, previous: str):
    global OUT
    OUT = ROOT / "benchmark" / version
    if (OUT / "items.jsonl").exists():
        sys.exit(f"benchmark/{version} exists and is frozen; build a new version instead")
    prev = {}
    for line in (open(ROOT / "benchmark" / previous / "items.jsonl") if previous != "-" else []):
        it = json.loads(line)
        prev[re.sub(r"-r\d+$", "", it["id"])] = it
    attdir = OUT / "attachments"
    attdir.mkdir(parents=True, exist_ok=True)
    out, ids = [], Counter()
    series = [(year, lang) for year in YEARS for lang in LANGS
              if (ROOT / f"benchmark/feas_items/{lang}/{year}/items.jsonl").exists()]
    for year, lang in series:
        zf = zip_for(lang, year)
        annex_pages = {}  # subject -> [(tasks or None = items that refer to it, [png], file name)]
        for info in zf.infolist():
            name = Path(info.filename).name
            if not name.lower().endswith(".pdf"):
                continue
            if year == "2025":
                hit = next(((subject, tasks) for pattern, subject, tasks in ANNEXES if pattern.search(name)), None)
                if hit and hit[0] in annex_pages:
                    hit = None
            else:
                subject = subject_of(name)
                hit = (subject, None) if PAST_ANNEX.search(name) and subject else None
            if hit:
                with pdfplumber.open(io.BytesIO(zf.read(info))) as pdf:
                    pngs = [save_png(p.to_image(resolution=110).original, attdir) for p in pdf.pages]
                annex_pages.setdefault(hit[0], []).append((hit[1], pngs, name))
        embedded = {}  # (pdf name, page) -> [png]
        items = [json.loads(line) for line in open(ROOT / f"benchmark/feas_items/{lang}/{year}/items.jsonl")]
        for it in items:
            for page in it["pages"]:
                key = (it["file"], page)
                if key in embedded:
                    continue
                with pdfplumber.open(io.BytesIO(pdf_bytes(zf, it["file"]))) as pdf:
                    p = pdf.pages[page - 1]
                    big = [im for im in p.images
                           if (im["x1"] - im["x0"]) * (im["bottom"] - im["top"]) / (p.width * p.height) > MIN_IMAGE_SHARE]
                    embedded[key] = [save_png(p.crop((max(im["x0"], 0), max(im["top"], 0), min(im["x1"], p.width),
                                                      min(im["bottom"], p.height))).to_image(resolution=150).original,
                                              attdir) for im in big]
            attachments, attachment_notes = [], []
            for page in it["pages"]:
                for png in embedded[(it["file"], page)]:
                    if png not in attachments:
                        attachments.append(png)
                        attachment_notes.append(f"image printed on exam page {page}")
            refers = REFERS.search(" ".join([it.get("context") or "", it["question"], it.get("issues") or ""]))
            for tasks, pngs, name in annex_pages.get(it["subject"], []):
                if (str(it["task"]) in tasks) if tasks is not None else refers:
                    attachments += pngs
                    attachment_notes.append(f"annex handed out with the exam: {name} ({len(pngs)} pages)")
            base = f"feas:fachausweis:{year}:{lang}:{it['subject']}:{it['task']}:{it['number']}"  # numbers repeat across tasks
            ids[base] += 1
            item_id = base if ids[base] == 1 else f"{base}#{ids[base]}"
            old = prev.get(item_id)
            new_content = {"kind": it["kind"], "context": it.get("context") or "", "question": it["question"],
                           "options": it.get("options") or [], "correct": it.get("correct") or [],
                           "answer": it.get("answer") or "", "notes": it.get("notes") or ""}
            if old and any(old[k] != new_content[k] for k in CONTENT):
                rev = re.search(r"-r(\d+)$", old["id"])
                item_id = f"{item_id}-r{int(rev.group(1)) + 1 if rev else 2}"
            elif old:
                item_id = old["id"]
            out.append({
                "id": item_id, "version": version, "exam": f"feas_fachausweis_{year}", "lang": lang, "as_of": year,
                "subject": it["subject"], "subject_name": SUBJECT_NAMES[it["subject"]],
                "task": str(it["task"]), "task_title": it.get("task_title") or "", "number": it["number"],
                "kind": it["kind"], "points": it.get("points"),
                "context": it.get("context") or "", "question": it["question"],
                "options": it.get("options") or [], "correct": it.get("correct") or [],
                "answer": it.get("answer") or "", "notes": it.get("notes") or "",
                "attachments": attachments, "attachment_notes": attachment_notes,
                "flagged": bool(it.get("issues")), "issues": it.get("issues") or "",
                "source": {"zip": it["zip"], "file": it["file"], "pages": it["pages"], "item_id": it["id"]},
            })
    problems = add_weights(out)  # exam weight per item (benchmark/weights.py); every paper must add up
    notes = [p for p in problems if p.startswith("note:")]
    if len(notes) < len(problems):
        sys.exit("weights do not add up:\n" + "\n".join(p for p in problems if p not in notes))
    print("\n".join(notes))
    with open(OUT / "items.jsonl", "w") as f:
        for it in out:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
    used = {a for it in out for a in it["attachments"]}
    for png in attdir.iterdir():  # keep only images an item uses
        if f"attachments/{png.name}" not in used:
            png.unlink()
    print(f"{len(out)} items, {len(used)} attachment images")
    for key in ("as_of", "lang", "subject", "kind"):
        print(key, dict(Counter(it[key] for it in out)))
    print("flagged", sum(it["flagged"] for it in out), "with attachments", sum(bool(it["attachments"]) for it in out),
          "duplicate numbers", sum(1 for v in ids.values() if v > 1))
    kept = {re.sub(r"-r\d+$", "", it["id"]) for it in out}
    print("unchanged", sum(1 for it in out if it["id"] in {p["id"] for p in prev.values()}),
          "revised (-rN)", sum(1 for it in out if re.search(r"-r\d+$", it["id"]) and it["id"] not in {p["id"] for p in prev.values()}),
          "new", sum(1 for it in out if re.sub(r"-r\d+$", "", it["id"]) not in prev),
          "retired", sum(1 for b in prev if b not in kept))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
