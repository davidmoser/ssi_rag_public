"""Try a logic system on past FEAS papers (not the benchmark): each task of a paper as one question, one report per task
with the official solution beside it. There is no grader here: the reports are for reading.

Uses the subscription: per task one draft, one mapping and, on a finding, one revision (Haiku).

Usage: uv run bot/logic/trial.py haiku-el-z3 --subject el --years 2024 [--tasks 2,4] [--lang de] [--parallel 3]
Reports: bot/logic/<subject>/trials/<system>/<year>-<lang>-<task>.md and index.md (internal: exam text, never publish).
"""
import argparse
import asyncio
import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from bot.logic.report import render, summary_row, write_index  # noqa: E402
from bot.pipeline import Question, answer, load_config  # noqa: E402

PASSAGES = ROOT / "text/feas_exams/fachausweis/past_passages.jsonl"
ANSWER_NOTE = "\n\nAnswer each sub-question. For statements or options, say which is correct."


def split(text: str) -> tuple[str, str]:
    """A tagged passage as (question without solution, official solution). Q question, A solution, X the marked option."""
    question, solution = [], []
    for line in text.splitlines():
        tag, _, rest = line.partition(" ")
        if tag == "A":
            solution.append(rest)
        elif tag == "X":
            question.append(rest)
            solution.append("(correct) " + rest)
        else:
            question.append(rest if tag == "Q" else line)
    return "\n".join(question), "\n".join(solution)


async def run(task: dict, config: dict, folder: Path, limit: asyncio.Semaphore) -> dict:
    name = f"{task['year']}-{task['lang']}-{task['task']}"
    question, solution = split(task["text"])
    async with limit:
        print("start", name, flush=True)
        try:
            state = await answer(Question(text=question + ANSWER_NOTE, lang=task["lang"], as_of=task["year"],
                                          subject=task["subject"]), config)
            record = next(t for t in state.trace if t.get("step") == "logic_check")
            text = render(f"{task['title']} ({task['year']}, {task['lang']})", question, record, solution)
        except Exception:  # one failing task must not stop the others
            error = traceback.format_exc()
            print("FAILED", name, error, flush=True)
            record = {"outcome": "failed", "error": error}
            text = render(f"{task['title']} ({task['year']}, {task['lang']})", question, record, solution)
    (folder / f"{name}.md").write_text(text)
    print("done", name, record.get("outcome"), flush=True)
    return summary_row(name, record)


async def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("system")
    ap.add_argument("--subject", default="el")
    ap.add_argument("--years", required=True, help="comma-separated, e.g. 2023,2024")
    ap.add_argument("--tasks", help="comma-separated task numbers; default all")
    ap.add_argument("--lang", default="de")
    ap.add_argument("--parallel", type=int, default=3)
    a = ap.parse_args()
    if "2025" in a.years.split(","):
        sys.exit("2025 is the benchmark paper: use the benchmark for it.")
    tasks = [json.loads(line) for line in PASSAGES.open()]
    tasks = [t for t in tasks if t["subject"] == a.subject and t["lang"] == a.lang and t["year"] in a.years.split(",")
             and (not a.tasks or str(t["task"]) in a.tasks.split(","))]
    folder = ROOT / "bot/logic" / a.subject / "trials" / a.system
    folder.mkdir(parents=True, exist_ok=True)
    config, limit = load_config(a.system), asyncio.Semaphore(a.parallel)
    rows = await asyncio.gather(*[run(t, config, folder, limit) for t in tasks])
    write_index(folder, sorted(rows, key=lambda r: r["name"]))
    print(f"{len(rows)} reports in {folder}")


if __name__ == "__main__":
    asyncio.run(main())
