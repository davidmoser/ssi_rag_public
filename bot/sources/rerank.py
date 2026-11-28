"""Listwise reranking with a language model (phase 5 step 5): one call gets the question and the numbered candidate
passages ("ref, heading (title): text", cut at CHARS) and names the TOP most useful in order. Measured on the recall
set in benchmark/analysis/rerank_search.py (Haiku, low effort: 90.2% of cited articles at 20 against 85.9% for the
hybrid order); used by the step hybrid_rerank.
"""
import json
import re

CHARS, TOP = 600, 30
PROMPT = """You rank passages of Swiss social insurance law (federal acts and ordinances) for the exam question \
below. Do not answer the question.

<question>
{question}
</question>

<passages>
{passages}
</passages>

Which passages hold the rules needed to answer the question? Return JSON only, no other text:
{{"ranking": [12, 3, 40]}}
with the numbers of the {top} most useful passages, the most useful first."""


def prompt(question: str, texts: list[str]) -> str:
    ps = "\n\n".join(f"[{j}] {t[:CHARS]}" for j, t in enumerate(texts, 1))
    return PROMPT.format(question=question, passages=ps, top=TOP)


def parse_ranking(text: str, n: int) -> list[int]:
    """0-based candidate indexes named in the reply, in order, valid and without repeats."""
    start, end = text.find("{"), text.rfind("}")
    try:
        nums = json.loads(text[start:end + 1]).get("ranking") or []
    except ValueError:  # broken JSON (Qwen, 39 of 428 replies): the numbers after "ranking"
        tail = text[text.find("ranking"):] if "ranking" in text else ""
        nums = [int(x) for x in re.findall(r"\d+", tail)]
        if not nums:
            raise
    out = []
    for x in nums:
        if isinstance(x, int) and 1 <= x <= n and x - 1 not in out:
            out.append(x - 1)
    return out


def order(ranking: list[int], n: int) -> list[int]:
    """The ranked indexes, then the candidates not named in their original order."""
    return ranking + [j for j in range(n) if j not in ranking]
