"""Grading check: a Markdown sheet of answers from one run, for a human to check, and read-back of the results.

  uv run benchmark/grading_sheet.py make <log file> <out.md> [--langs de,fr,it] [--below 1.0] [--kinds k1,k2]
      writes every answer of the run in the given languages (default all) whose score is below --below (default
      1.0 = everything without full points; use 1.01 for all answers) and of the given kinds (default all).
      Per answer: exam reference (task, solution paper, page), extraction notes, context and question, options
      (choice questions), official solution and marking notes, the model's answer, the result (grader's points and
      reasoning, or the automatic comparison for choice questions), for French/Italian questions the German version
      of the same question, and the fields "**Your points:** ___ of N" and "**Comment:**".
  uv run benchmark/grading_sheet.py compare <sheet.md>
      reads the filled-in points and compares them with the run's.

The sheet holds exam text: keep it local (not for upload or publication).
"""
import json
import re
import sys
from pathlib import Path

from inspect_ai.log import read_eval_log

HERE = Path(__file__).resolve().parent
CHOICE = ("single_choice", "multiple_choice", "true_false", "matching")
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
base = lambda item_id: re.sub(r"-r\d+$", "", str(item_id))


def _block(text: str) -> str:
    return "\n".join("> " + line if line.strip() else ">" for line in (text or "(none)").strip().splitlines())


def _items() -> dict:
    """Items of the newest benchmark version by base ID."""
    newest = max(HERE.glob("v*/items.jsonl"), key=lambda p: int(p.parent.name[1:]))
    return {base(it["id"]): it for it in map(json.loads, open(newest))}


def _reference(it: dict) -> str:
    src = it.get("source", {})
    pages = ", ".join(f"PDF page {p} (printed Seite {p - 1})" for p in src.get("pages", []))
    title = f" “{it['task_title']}”" if it.get("task_title") else ""
    return (f"Exam: task {it.get('task')}{title}, question {it.get('number')}. Solution paper "
            f"`{src.get('file', '?')}`, {pages or 'page ?'} (in `{src.get('zip', '?')}`; the question paper has the "
            "same task numbers).")


def _options(it: dict) -> list[str]:
    return [f"> {LETTERS[i]}. {o}" for i, o in enumerate(it.get("options") or [])]


def _points(share: float, w: float) -> float:
    """Points behind the grader's share. The grader writes the share with two decimals (2.75 of 7 -> 0.39), so
    share x points is off by up to 0.005 x points; exam points are given in quarters, so round back to those."""
    quarters = round(share * w * 4) / 4
    return quarters if abs(quarters - share * w) <= 0.005 * w + 1e-9 else share * w


def make(log_path: str, out: str, langs: list[str], below: float, kinds: list[str] | None):
    log = read_eval_log(log_path)
    items = _items()
    model = log.eval.model.split("/")[-1]
    samples = [s for s in log.samples if s.metadata["lang"] in langs and list(s.scores.values())[0].value < below - 1e-9
               and (not kinds or s.metadata["kind"] in kinds)]
    samples.sort(key=lambda s: (s.metadata["subject"], str(s.id)))
    out_path = Path(out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# Grading check: {model}", "",
             f"Run: `{Path(log_path).name}` ({log.eval.created[:16]}, tags: {', '.join(log.tags or [])}). "
             f"Selection: languages {', '.join(langs)}; answers with score below {below:g}"
             + (f"; kinds {', '.join(kinds)}" if kinds else "") + f". {len(samples)} answers.", "",
             "For each answer, write the points you would give in **Your points** (against the official solution and "
             "marking notes) and anything notable in **Comment**: grader too strict or too generous, question or "
             "official solution faulty or unclear, answer key wrong. Keep the line format, so the sheet can be read back "
             f"with `uv run benchmark/grading_sheet.py compare {out_path.relative_to(HERE.parent)}`.", "",
             "Choice questions are not graded by the grader but compared with the answer key; for them the question is "
             "whether the model or the key is wrong. French and Italian questions show the German version of the same "
             "question below the answer.", "",
             "Exam text: keep this file local.", ""]
    for i, s in enumerate(samples, 1):
        md, sc = s.metadata, list(s.scores.values())[0]
        it = items.get(base(s.id), {})
        w = float(md.get("weight") or it.get("weight") or 0)
        lines += [f"## {i}. {md['lang']} {md['subject'].upper()} {md['number']} ({w:.3g} points, {md['kind']})", "",
                  _reference(it), "", f"ID: `{s.id}`", ""]
        if it.get("issues"):
            lines += ["**Extraction notes** (doubts noted when the question was taken from the PDF)", "",
                      _block(it["issues"]), ""]
        if md.get("context"):
            lines += ["**Context**", "", _block(md["context"]), ""]
        lines += ["**Question**", "", _block(md["question"]), ""]
        correct = ""
        if md["kind"] in CHOICE:
            lines += ["**Options**", "", *_options(it), ""]
            correct = ", ".join(LETTERS[it["options"].index(c)] for c in it.get("correct", []) if c in it["options"])
            lines += [f"**Answer key:** {correct}", ""]
            if md.get("answer"):
                lines += ["**Official explanation**", "", _block(md["answer"]), ""]
        else:
            lines += ["**Official solution**", "", _block(md.get("answer")), ""]
        if md.get("notes"):
            lines += ["**Marking notes**", "", _block(md["notes"]), ""]
        lines += [f"**Answer ({model})**", "", _block(s.output.completion), ""]
        if md["kind"] in CHOICE:
            lines += [f"**Automatic:** answered {sc.answer or 'nothing'}, key {correct} = {sc.value * w:.2f} of {w:.3g}",
                      ""]
        else:
            reasoning = re.sub(r"\n?\s*(SCORE|GRADE)\W*:?\W*[\d.,]+\s*$", "", sc.explanation or "").strip()
            lines += [f"**Grader:** {_points(sc.value, w):g} of {w:.3g} (score {sc.value:.2f})", "",
                      "<details><summary>Grader's reasoning</summary>", "", reasoning or "(none)", "", "</details>", ""]
        if md["lang"] != "de":
            de = items.get(re.sub(r":(fr|it):", ":de:", base(s.id)))
            if de:
                lines += ["<details><summary>German version of this question</summary>", ""]
                if de.get("context"):
                    lines += ["**Kontext**", "", _block(de["context"]), ""]
                lines += ["**Frage**", "", _block(de["question"]), ""]
                if de.get("options"):
                    lines += ["**Optionen**", "", *_options(de), ""]
                lines += ["**Lösung**", "", _block(de.get("answer") or ", ".join(de.get("correct") or [])), ""]
                if de.get("notes"):
                    lines += ["**Korrekturhinweis**", "", _block(de["notes"]), ""]
                lines += ["</details>", ""]
            else:
                lines += ["(No German item with the same number; numbering differs in this subject.)", ""]
        lines += [f"**Your points:** ___ of {w:.3g}", "", "**Comment:** ", "", "---", ""]
    out_path.write_text("\n".join(lines))
    print(f"{out_path} ({len(samples)} answers)")


def compare(sheet: str):
    text = Path(sheet).read_text()
    rows = []
    for part in re.split(r"\n## \d+\. ", text)[1:]:
        title = part.splitlines()[0]
        run = (re.search(r"\*\*Grader:\*\* [\d.]+ of the points = ([\d.]+) of ([\d.]+)", part)  # sheets before 10-28
               or re.search(r"\*\*Grader:\*\* ([\d.]+) of ([\d.]+) \(score", part)
               or re.search(r"\*\*Automatic:\*\* .* = ([\d.]+) of ([\d.]+)", part))
        mine = re.search(r"\*\*Your points:\*\* *([\d.,]+) *of", part)
        comment = re.search(r"\*\*Comment:\*\* *(.*)", part)
        if run:
            rows.append((title, float(run.group(1)), float(run.group(2)),
                         float(mine.group(1).replace(",", ".")) if mine else None,
                         comment.group(1).strip() if comment else ""))
    for title, g, w, m, c in rows:
        flag = "" if m is None or abs(g - m) < 0.01 else "  <-- differs"
        print(f"{title[:60]:60} run {g:5.2f}  you {'-' if m is None else f'{m:5.2f}'} of {w:g}{flag}  {c[:60]}")
    done = [r for r in rows if r[3] is not None]
    if done:
        gs, ms, ws = sum(r[1] for r in done), sum(r[3] for r in done), sum(r[2] for r in done)
        print(f"\n{len(done)} of {len(rows)} filled in: run {gs:.1f}, you {ms:.1f} of {ws:g} points "
              f"(run minus you: {gs - ms:+.1f})")


def _opt(name: str, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


if __name__ == "__main__":
    if sys.argv[1] == "make":
        make(sys.argv[2], sys.argv[3], _opt("--langs", "de,fr,it").split(","), float(_opt("--below", "1.0")),
             [k for k in _opt("--kinds", "").split(",") if k] or None)
    else:
        compare(sys.argv[2])
