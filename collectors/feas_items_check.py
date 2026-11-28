"""Check the question/answer items of a FEAS exam series against the colour-tagged solution text, and collect them.

Items are written per subject by reading the tagged text (collectors/FEAS_ITEMS.md) to
benchmark/feas_items/<lang>/<year>/items/<subject>.json. This script checks, per subject:
  - schema: required fields and kinds
  - verbatim: every line of question, context, options, correct, answer, notes occurs in the tagged text
    (after normalising whitespace, quotes and line-end hyphenation)
  - coverage: every red line (A), red part of a mixed line (M ⟦…⟧) and ticked row (X) occurs in some item
and writes benchmark/feas_items/<lang>/<year>/items.jsonl (all subjects, with series metadata) and
check.json (the findings). Exit code 1 if any subject has schema errors.

Usage: uv run collectors/feas_items_check.py 2025 [lang ...] [--tidy]
  --tidy  repair glued ticks in hyphenated words and drop leading solution headings in answers (kept only if the
          repaired text is verbatim), and write the items files back
"""
import json
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import FEAS_ITEMS, ROOT, get_logger

SOURCE = "feas_exams"
KINDS = {"open", "single_choice", "multiple_choice", "true_false", "matching", "table", "fill_in"}
FIELDS = ["number", "task", "question", "kind", "options", "correct", "answer", "notes", "context", "pages", "issues"]
log = get_logger("feas_items_check")


HEADING = re.compile(r"^(lösungsvorschl(ag|äge)|solutions? propos[ée]es?|propositions? de solutions?|"
                     r"propost[ae] di soluzion[ei]|soluzion[ei] propost[ae]|propositions?|soluzion[ei]|solutions?)"
                     r"(\s+\d{1,2}(\.\d{1,2})*)?\s*:?\s*", re.I)


def norm(s: str) -> str:
    s = unicodedata.normalize("NFC", s)
    s = re.sub(r"\[\[.*?\]\]", " ", s).replace("⟦", "").replace("⟧", "")
    s = s.replace("’", "'").replace("‘", "'").replace("`", "'").replace("«", '"').replace("»", '"')
    s = s.replace("„", '"').replace("“", '"').replace("”", '"').replace("–", "-").replace("—", "-").replace("­", "")
    s = re.sub(r"(?<=\w)-\s+(?=[a-zäöüàâçéèêëîïôûùüÿœ])", "", s)  # line-end hyphenation
    return re.sub(r"\s+", " ", s).strip().lower()


def tidy(items, corpus):
    """Repairs that are kept only if the repaired text occurs in the tagged text:
    - a tick glued into a hyphenated word ("den Anx\nspruch" -> "den Anspruch")
    - a leading solution heading line in `answer` ("Lösungsvorschlag", "Soluzione proposta")."""
    changed = 0
    for it in items:
        for f in ("question", "context", "answer", "notes"):
            s = it.get(f) or ""
            fixed = re.sub(r"(\w)[xX]\n(?=[a-zäöüàâçéèêëîïôûùœ])", r"\1", s)
            if fixed != s and all(norm(x) in corpus for x in fixed.split("\n") if x.strip()):
                it[f] = fixed; changed += 1
        lines = (it.get("answer") or "").split("\n")
        while lines and HEADING.fullmatch(lines[0].strip()):
            lines.pop(0)
        if "\n".join(lines) != (it.get("answer") or ""):
            it["answer"] = "\n".join(lines); changed += 1
    return changed


def check_subject(tagged: Path, items_file: Path, fix: bool = False):
    lines = []
    for raw in tagged.read_text().splitlines():
        m = re.match(r"^([QAXM-]) p(\d+) (.*)$", raw)
        if m:
            lines.append((m.group(1), int(m.group(2)), m.group(3)))
    tick = re.compile(r"^[Xx✓✔]$")  # a bare tick between the halves of a hyphenated word must not break the text
    corpus = norm(" ".join(re.sub(r"⟦[Xx✓✔]⟧", "", t) for k, _, t in lines if not (k == "A" and tick.match(t.strip()))))
    items = json.loads(items_file.read_text())
    if fix and tidy(items, corpus):
        items_file.write_text(json.dumps(items, ensure_ascii=False, indent=1))
    errors, not_verbatim = [], []
    for i, it in enumerate(items):
        missing = [f for f in FIELDS if f not in it]
        if missing:
            errors.append(f"item {i} ({it.get('number')}): missing fields {missing}")
        if it.get("kind") not in KINDS:
            errors.append(f"item {i} ({it.get('number')}): kind {it.get('kind')!r}")
        if it.get("kind") in ("single_choice", "multiple_choice") and (len(it.get("options") or []) < 2 or not it.get("correct")):
            errors.append(f"item {i} ({it.get('number')}): choice question without options/correct")
        if not it.get("question"):
            errors.append(f"item {i} ({it.get('number')}): empty question")
        if not (it.get("answer") or it.get("correct")):
            errors.append(f"item {i} ({it.get('number')}): no answer")
        for f in ("question", "context", "answer", "notes"):
            for line in (it.get(f) or "").split("\n"):
                # "label: value" from table cells; "____" marks a gap in a fill-in text
                parts = [x for x in re.split(r":\s+|\s+\|\s+|_{3,}", line) if norm(x)]
                n = norm(line)
                n = n[:-1] if n.endswith("-") else n
                if line.strip() and n not in corpus and not all(norm(x) in corpus for x in parts):
                    not_verbatim.append({"item": it.get("number"), "field": f, "text": line})
        for f in ("options", "correct"):
            for opt in it.get(f) or []:
                if it.get("kind") == "true_false" and f == "correct":
                    continue  # the label (Richtig/Falsch ...) comes from the tick's column
                if norm(opt) not in corpus:
                    not_verbatim.append({"item": it.get("number"), "field": f, "text": opt})
    covered = norm(" ".join(" ".join([it.get("answer") or "", it.get("notes") or "", it.get("question") or "",
                                      " ".join(it.get("correct") or []), " ".join(it.get("options") or [])])
                            for it in items))
    heading = HEADING
    # bare sub-question label of a combined answer block, or a task heading repeated above its solution
    label = re.compile(r"^(\d{1,2}(\.\d{1,2})*\.?|(aufgabe|tâche|tache|compito|esercizio|question|exercice)\s+"
                       r"\d{1,2}(\.\d{1,2})*\s*(\(.*\))?)$")

    def needed(k, t):
        """Red parts of a line that must be found in some item."""
        if k == "A":
            return [re.sub(r"^[Xx✓✔]\s+", "", t)]  # a red tick printed in front of the option/statement
        if k == "M":
            return re.findall(r"⟦(.*?)⟧", t)
        if k == "X":
            return [re.sub(r"\s*\[\[.*?\]\]$", "", t)]
        return []

    def found(part):
        n = heading.sub("", norm(part), count=1)  # "Lösungsvorschlag: CHF 450" -> "CHF 450"
        if not n or label.match(n):
            return True
        if n.endswith("-"):  # hyphenated at the line end: the joined word starts with this
            n = n[:-1]
        return n in covered

    uncovered = [{"page": p, "kind": k, "text": t} for k, p, t in lines for part in needed(k, t) if not found(part)]
    return items, errors, not_verbatim, uncovered


def main(year: str, langs: list[str], fix: bool = False):
    bad = False
    for lang in langs or ["de", "fr", "it"]:
        base = FEAS_ITEMS / lang / year
        index = json.loads((base / "index.json").read_text())
        report, all_items = {}, []
        for subject, info in sorted(index["subjects"].items()):
            items_file = base / "items" / f"{subject}.json"
            if not items_file.exists():
                report[subject] = {"status": "no items file"}
                continue
            items, errors, not_verbatim, uncovered = check_subject(ROOT / info["tagged"], items_file, fix)
            bad |= bool(errors)
            kinds = {}
            for it in items:
                kinds[it.get("kind")] = kinds.get(it.get("kind"), 0) + 1
            report[subject] = {"items": len(items), "kinds": kinds, "schema_errors": errors,
                               "not_verbatim": not_verbatim, "uncovered_red_lines": uncovered,
                               "flagged_by_reader": [{"item": it.get("number"), "issues": it["issues"]}
                                                     for it in items if it.get("issues")]}
            for n, it in enumerate(items, 1):
                all_items.append({"id": f"{SOURCE}:fachausweis:{year}:{lang}:{subject}:{n:03d}", "source": SOURCE,
                                  "level": "fachausweis", "year": year, "lang": lang, "subject": subject,
                                  "file": info["file"], "zip": index["zip"], **it})
            log.info(f"{lang} {year} {subject}: {len(items)} items, {len(errors)} schema errors, "
                     f"{len(not_verbatim)} not verbatim, {len(uncovered)} uncovered red lines")
        (base / "check.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
        with open(base / "items.jsonl", "w") as f:
            for it in all_items:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
        print(f"== {lang} {year}: {len(all_items)} items")
        for subject, r in report.items():
            if "items" in r:
                print(f"  {subject:20} items {r['items']:3}  schema errors {len(r['schema_errors']):2}  not verbatim "
                      f"{len(r['not_verbatim']):3}  uncovered red {len(r['uncovered_red_lines']):3}  flagged "
                      f"{len(r['flagged_by_reader']):2}  {r['kinds']}")
            else:
                print(f"  {subject:20} {r['status']}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--tidy"]
    main(args[0], args[1:], fix="--tidy" in sys.argv)
