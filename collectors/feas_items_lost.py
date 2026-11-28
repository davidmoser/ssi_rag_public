"""After editing FEAS item files: list exam text that was in some item before (git HEAD) and is in no item now.

Compares, per language and subject, every line of `context`, `question` and `options` in the committed version of
benchmark/feas_items/<lang>/<year>/items/<subject>.json with all text (context, question, options, answer,
notes) of the working-tree version. Gaps written as "____" in fill-in texts are treated as wildcards. Used by the item
review (collectors/FEAS_ITEMS.md, "Review"): moving text between items is fine, losing it is not.

Usage: uv run collectors/feas_items_lost.py 2025 [lang ...]
"""
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import ROOT
from feas_items_check import norm

FIELDS_BEFORE = ("context", "question")
FIELDS_AFTER = ("context", "question", "answer", "notes")


def lines_of(items, fields, with_options):
    out = []
    for it in items:
        for f in fields:
            out += [x for x in (it.get(f) or "").split("\n") if norm(x)]
        if with_options:
            out += [x for x in it.get("options") or [] if norm(x)]
    return out


def present(line: str, corpus: str) -> bool:
    parts = [norm(p) for p in re.split(r"_{3,}", line) if norm(p)]
    n = norm(line)
    n = n[:-1] if n.endswith("-") else n
    return n in corpus or (parts and all(p.rstrip("-") in corpus for p in parts))


def main(year: str, langs: list[str]):
    total = 0
    for lang in langs or ["de", "fr", "it"]:
        base = Path(f"benchmark/feas_items/{lang}/{year}/items")
        for f in sorted((ROOT / base).glob("*.json")):
            rel = str(base / f.name)
            old = subprocess.run(["git", "show", f"HEAD:{rel}"], cwd=ROOT, capture_output=True, text=True)
            if old.returncode != 0:
                continue
            before = lines_of(json.loads(old.stdout), FIELDS_BEFORE, True)
            after = json.loads(f.read_text())
            corpus = norm(" ".join(lines_of(after, FIELDS_AFTER, True) + [c for it in after for c in it.get("correct") or []]))
            lost = [x for x in dict.fromkeys(before) if not present(x, corpus)]
            total += len(lost)
            if lost:
                print(f"== {lang} {f.stem}: {len(lost)} lines lost")
                for x in lost:
                    print("   ", x[:150])
    print(f"lost lines: {total}")
    sys.exit(1 if total else 0)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
