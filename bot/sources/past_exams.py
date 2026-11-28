"""Source: earlier FEAS Berufsprüfung tasks with their official solutions (past-exam RAG).

Passages come from collectors/feas_past.py (text/feas_exams/fachausweis/past_passages.jsonl: one task of one solution
paper, 2017-2024, de/fr/it). For each question the step searches the passages of the same subject and
language from years before the item's law date (`as_of`), so the 2025 benchmark series itself is never retrieved.
Search: SQLite FTS5 (BM25) over the passage text, the query being the question text (for benchmark items: context, question and options)
(every word of 3+ letters, OR-ed; diacritics folded). The k best passages go in front of the question, with a note
that their law and amounts are those of their year.

Used by the bot step `past_exams` (bot/steps.py); the IDs of the passages given to each question are in the trace.

Check retrieval without model calls: uv run bot/sources/past_exams.py <benchmark item id> [k]
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PASSAGES = ROOT / "text" / "feas_exams" / "fachausweis" / "past_passages.jsonl"
MAX_CHARS = 30000  # all passages together; the lowest-ranked are dropped beyond this
MAX_TERMS = 80

HEADER = {
    "intro": "Earlier exam tasks with their official solutions (FEAS Berufsprüfung, same subject, earlier years), "
             "found by text search for this question. They show how the examiners frame such tasks and what they "
             "expect in an answer. Law, amounts and limits are those of the year shown: check that each rule and "
             "figure still applies in {as_of} before using it. They may also be unrelated to this question.",
    "tags": "Line tags: Q = text of the exam paper, A = official solution (printed in red), X = option ticked in the "
            "official solution, M = line with solution parts marked ⟦…⟧. Untagged passages (older papers) print the "
            "solution in the same text, usually after \"Lösungsvorschlag\" / \"Solution\" / \"Soluzione\".",
}


class PastExams:
    def __init__(self, path: Path = PASSAGES):
        self.passages = [json.loads(line) for line in open(path)]
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.execute("create virtual table p using fts5(text, subject unindexed, lang unindexed, year unindexed, "
                        "tokenize='unicode61 remove_diacritics 2')")
        self.db.executemany("insert into p(rowid, text, subject, lang, year) values (?, ?, ?, ?, ?)",
                            [(i, re.sub(r"^[QAXM-] ", "", p["text"], flags=re.M), p["subject"], p["lang"], p["year"])
                             for i, p in enumerate(self.passages)])

    def search(self, query: str, subject: str, lang: str, before_year: str, k: int = 5) -> list[dict]:
        terms = list(dict.fromkeys(w.lower() for w in re.findall(r"[^\W\d_]{3,}", query)))[:MAX_TERMS]
        if not terms:
            return []
        rows = self.db.execute("select rowid from p where p match ? and subject = ? and lang = ? and year < ? "
                               "order by bm25(p) limit ?",
                               (" OR ".join(f'"{t}"' for t in terms), subject, lang, before_year, k)).fetchall()
        return [self.passages[r[0]] for r in rows]


def item_query(md: dict) -> str:
    return "\n".join([md.get("context") or "", md.get("question") or "", "\n".join(md.get("options") or [])])


def render(passages: list[dict], as_of: str) -> str:
    blocks, total = [], 0
    for p in passages:
        block = f"### {p['year']} – task {p['task']}{': ' + p['title'] if p['title'] else ''}\n{p['text']}"
        if blocks and total + len(block) > MAX_CHARS:
            break
        blocks.append(block)
        total += len(block)
    return "\n\n".join([HEADER["intro"].format(as_of=as_of), HEADER["tags"], *blocks,
                        "=== End of the earlier exam tasks. The question to answer follows. ==="])


_INDEX: PastExams | None = None


def index() -> PastExams:
    global _INDEX
    if _INDEX is None:
        _INDEX = PastExams()
    return _INDEX


if __name__ == "__main__":
    items = {json.loads(line)["id"]: json.loads(line) for line in open(ROOT / "benchmark" / "v2" / "items.jsonl")}
    it = items[sys.argv[1]]
    found = index().search(item_query(it), it["subject"], it["lang"], it["as_of"], int(sys.argv[2]) if len(sys.argv) > 2 else 5)
    print(it["context"][:300], "\n", it["question"][:500], "\n")
    for p in found:
        print("---", p["id"], p["title"][:80], len(p["text"]))
    print(f"\nprompt block: {len(render(found, it['as_of']))} characters")
