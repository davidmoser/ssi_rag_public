"""Check a benchmark version for solution text in what the model sees (context, question, options).

Red (solution) text comes from the colour-tagged solution papers of the item's exam year
(text/feas_exams/fachausweis/<lang>/<year>/*.txt, regenerate with collectors/feas_parse.py or feas_past.py if missing):
A lines and the ⟦red⟧ parts of M lines, at least 25 characters long. Past papers often print the solution in black,
so every item is also checked against its own answer and notes (lines of at least 25 characters). Matches are listed
for a human look: some solutions reprint exam text, which is no leak.

Usage: uv run benchmark/check_leaks.py v1      (or past1)
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collectors"))
from feas_items_check import norm  # noqa: E402


def red_parts(lang: str, year: str = "2025") -> dict[str, list[str]]:
    index = json.loads((ROOT / f"benchmark/feas_items/{lang}/{year}/index.json").read_text())
    out = {}
    for subject, info in index["subjects"].items():
        parts = []
        for raw in (ROOT / info["tagged"]).read_text().splitlines():
            m = re.match(r"^([QAXM]) p\d+ (.*)$", raw)
            if not m:
                continue
            kind, text = m.groups()
            parts += [text] if kind == "A" else re.findall(r"⟦(.*?)⟧", text) if kind == "M" else []
        out[subject] = [p for p in map(norm, parts) if len(p) >= 25]
    return out


def main(version: str):
    red = {}
    hits = []
    for line in open(ROOT / "benchmark" / version / "items.jsonl"):
        it = json.loads(line)
        key = (it["lang"], it.get("as_of") or "2025")
        if key not in red:
            red[key] = red_parts(*key)
        shown = norm(" ".join([it["context"], it["question"]] + it["options"]))
        own = [n for n in map(norm, (it["answer"] + "\n" + it["notes"]).split("\n")) if len(n) >= 25]
        found = [p for p in dict.fromkeys(red[key].get(it["subject"], []) + own) if p in shown]
        if found:
            hits.append((it["id"], it["kind"], found))
    print(f"{len(hits)} items show red solution text (check each: reprinted exam text is fine)")
    for item_id, kind, found in hits:
        print(f"  {item_id} ({kind}): {' | '.join(f[:80] for f in found[:2])}")


if __name__ == "__main__":
    main(sys.argv[1])
