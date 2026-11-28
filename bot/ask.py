"""Ask the SSI RAG bot one question from the command line, with a named system (bot/configs/<name>.yaml).

Prints the answer, then the trace (what each step did). With a claudecode/ model the call goes through Claude Code on
the subscription (one question = one model call per generate step).

Usage: uv run bot/ask.py <system> "<question>" [--lang de] [--as-of 2026] [--subject ahv] [--image file.png ...]
       uv run bot/ask.py opus-past-exams "Wie hoch ist der AHV-Mindestbeitrag für Nichterwerbstätige?" --subject ahv
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot.pipeline import Question, answer  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("system")
    ap.add_argument("question")
    ap.add_argument("--lang", default="de", choices=["de", "fr", "it"])
    ap.add_argument("--as-of", default="2026")
    ap.add_argument("--subject", help="benchmark subject (ahv, iv, bv, ...); sources such as past_exams filter on it")
    ap.add_argument("--image", action="append", default=[])
    a = ap.parse_args()
    state = asyncio.run(answer(Question(text=a.question, lang=a.lang, as_of=a.as_of, subject=a.subject,
                                        images=[str(Path(i).resolve()) for i in a.image]), a.system))
    print(state.output.completion)
    print("\n--- trace")
    for record in state.trace:
        print(json.dumps(record, ensure_ascii=False))


if __name__ == "__main__":
    main()
