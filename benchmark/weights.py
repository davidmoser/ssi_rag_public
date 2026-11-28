"""Exam weights for benchmark items: the points each question is worth in the FEAS exam.

- printed: the item's own points as printed in the exam ("Aufgabe 4.1 (2 Punkte)", marking notes)
- corrected: printed points that are a misprint in one edition (CORRECTIONS), set to the other editions' value
- derived: for items without printed points, the task total ("Aufgabe 1: ... (5 Punkte)", read from the tagged
  solution text) minus the printed points of the task's other items, divided equally among the items without points
Check: the weights of a subject add up to the points of that exam part (EXAM_POINTS, from the papers' cover pages).

Usage: uv run benchmark/weights.py v2      # report per subject and anomalies for a built version
"""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TASK_WORD = r"(?:Aufgabe|Tâche|Tache|Compito|Esercizio|Exercice)"
POINTS = r"(?i:\(\s*(\d+(?:[.,]\d+)?)\s*(?:Punkte?|points?|punti|punto)\s*\))"
TASK_HEAD = re.compile(rf"^{TASK_WORD}\s+(\d+)\s*[:.](?!\d)")
CONTINUED = re.compile(r"\((Fortsetzung|suite|continuazione|seguito)\)", re.I)
# maximum points per written paper (subject), from the cover pages ("Maximale Punktezahl")
EXAM_POINTS = {"ahv": 80, "iv": 80, "uv": 80, "bv": 80, "alv": 80, "soziale_sicherheit": 60, "el": 60,
               "eo_fz": 40, "mv": 40, "recht": 40, "koordination": 40}


# Misprints in one edition (same exam in all languages; the cover pages give 80 and 60 points):
# (lang, subject, task, item number) -> points from the other editions
CORRECTIONS = {
    ("it", "ahv", "10", "10"): (16.0, "it heading prints 15 points; de/fr print 16, the AHV paper has 80 points"),
    ("it", "el", "5", "5.2"): (5.0, "it prints 2 points; de prints 5 and the task total of 6 needs 5"),
}


# Past papers whose task headings do not add up to the cover page's maximum: weights stay as printed
SHORT_PAPERS = {("2024", "de", "uv"): "its task headings add up to 79 of the 80 points on the cover page"}


def task_totals(lang: str, year: str = "2025") -> dict[tuple[str, str], float]:
    """(subject, task number) -> task points, from the task headings of the tagged solution text."""
    index = json.loads((ROOT / f"benchmark/feas_items/{lang}/{year}/index.json").read_text())
    out = {}
    for subject, info in index["subjects"].items():
        lines = [re.sub(r"^[QAXM-] p\d+ ", "", l) for l in (ROOT / info["tagged"]).read_text().splitlines()]
        for i, line in enumerate(lines):
            m = TASK_HEAD.match(line)
            if not m or CONTINUED.search(line):
                continue
            # headings may wrap: "... surobli-" / "gatoire (20 points)", "... (3" / "punti)"
            joined = line + (" " + lines[i + 1] if i + 1 < len(lines) and not re.search(POINTS, line) else "")
            pts = re.search(POINTS, joined)
            if pts and (subject, m.group(1)) not in out:
                out[(subject, m.group(1))] = float(pts.group(1).replace(",", "."))
    return out


def cover_points(lang: str, year: str) -> dict[str, float]:
    """subject -> maximum points of the paper, from its cover page ("Maximale Punktzahl 80"); for past papers, whose
    totals differ from EXAM_POINTS in some years."""
    index = json.loads((ROOT / f"benchmark/feas_items/{lang}/{year}/index.json").read_text())
    out = {}
    for subject, info in index["subjects"].items():
        text = (ROOT / info["tagged"]).read_text()
        m = re.search(r"Maximale Punkte?zahl\D{0,40}?(\d+(?:[.,]\d+)?)", text)
        if m:
            out[subject] = float(m.group(1).replace(",", "."))
    return out


def add_weights(items: list[dict]) -> list[str]:
    """Set `weight` and `weight_source` on each item (in place). Returns a list of anomalies; those starting with
    "note:" are known and accepted (scaled task points, SHORT_PAPERS)."""
    papers = {(it.get("as_of") or "2025", it["lang"]) for it in items}
    totals = {(year, lang): task_totals(lang, year) for year, lang in papers}
    by_task = defaultdict(list)
    for it in items:
        by_task[(it.get("as_of") or "2025", it["lang"], it["subject"], str(it["task"]))].append(it)
    problems = []
    for (year, lang, subject, task), group in by_task.items():
        where = f"{lang} {subject}" if year == "2025" else f"{year} {lang} {subject}"
        printed = [it for it in group if it.get("points") is not None]
        missing = [it for it in group if it.get("points") is None]
        for it in printed:
            fix = CORRECTIONS.get((lang, subject, task, re.sub(r"-r\d+$", "", str(it["number"]))))
            if fix:
                it["weight"], it["weight_source"] = fix[0], "corrected"
            else:
                it["weight"], it["weight_source"] = float(it["points"]), "printed"
        total = totals[(year, lang)].get((subject, task))
        if not missing:
            # past papers: printed item points that miss the task total (points of a question repeated on each of
            # its parts, misprints) are scaled to the total
            got = sum(it["weight"] for it in printed)
            if year != "2025" and total and got and abs(got - total) > 0.01:
                problems.append(f"note: {where} task {task}: printed points {got:g} scaled to the task total {total:g}")
                for it in printed:
                    it["weight"], it["weight_source"] = it["weight"] * total / got, "scaled"
            continue
        fix = CORRECTIONS.get((lang, subject, task, task))
        if fix:
            total = fix[0]
        if total is None:
            problems.append(f"{where} task {task}: no task total found; {len(missing)} items weighted 1")
            for it in missing:
                it["weight"], it["weight_source"] = 1.0, "unknown"
            continue
        rest = total - sum(it["weight"] for it in printed)
        if rest <= 0:
            problems.append(f"{where} task {task}: printed points {total - rest:g} >= task total {total:g}; "
                            f"{len(missing)} items without points weighted 0")
        for it in missing:
            it["weight"], it["weight_source"] = max(rest, 0) / len(missing), "derived"
    sums = defaultdict(float)
    for it in items:
        sums[(it.get("as_of") or "2025", it["lang"], it["subject"])] += it["weight"]
    for (year, lang, subject), total in sorted(sums.items()):
        expected = EXAM_POINTS.get(subject) if year == "2025" else cover_points(lang, year).get(subject, EXAM_POINTS.get(subject))
        if (year, lang, subject) in SHORT_PAPERS:
            problems.append(f"note: {year} {lang} {subject}: weights add up to {total:g}; "
                            f"{SHORT_PAPERS[(year, lang, subject)]}")
        elif expected is not None and abs(total - expected) > 0.01:
            where = f"{lang} {subject}" if year == "2025" else f"{year} {lang} {subject}"
            problems.append(f"{where}: weights add up to {total:g}, exam part has {expected:g}")
    return problems


def main(version: str):
    items = [json.loads(l) for l in open(ROOT / "benchmark" / version / "items.jsonl")]
    if not all("weight" in it for it in items):
        problems = add_weights(items)
    else:
        problems = []
    sums, src = defaultdict(float), defaultdict(lambda: defaultdict(int))
    for it in items:
        sums[(it["lang"], it["subject"])] += it["weight"]
        src[(it["lang"], it["subject"])][it["weight_source"]] += 1
    for key in sorted(sums):
        print(f"  {key[0]} {key[1]:20} {sums[key]:6.2f} of {EXAM_POINTS.get(key[1])}  {dict(src[key])}")
    print("anomalies:", len(problems))
    for p in problems:
        print("  ", p)


if __name__ == "__main__":
    main(sys.argv[1])
