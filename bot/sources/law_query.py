"""Search the law corpus for one question (phase 3 step 3): which passages should the bot see?

Three lists, merged by reciprocal rank fusion (RRF: score = sum of 1 / (60 + rank) over the lists a passage is in):
  1. question  BM25 on the question's own words (context, question, options)
  2. terms     BM25 on search terms written by a cheap model call (PLAN_PROMPT): the legal words the rule is likely
               written in, since BM25 matches words only and questions use everyday language
  3. named     exact lookup of the articles and Rz the same call names as likely sources
Optionally (`near` > 0) a fourth list: the articles within `near` numbers of each named one
(the model often names a neighbour of the right article). Only passages valid during the question's law period (`as_of`: the exam year, see law.period) and in its language.
One passage per reference. Optionally (`cited` > 0) the articles most often cited in the top passages are added at the end.

retrieve() returns the passages and one trace record (the plan, each list's refs, the merged refs).

Try it on development items (2017-2024; test items 2025 are refused):
  uv run bot/sources/law_query.py <benchmark item id> [--k 15] [--cited 0] [--model claudecode/haiku] [--no-plan]
"""
import asyncio
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "collectors"))
from citations import find_citations

from bot.sources.law import index

ROOT = Path(__file__).resolve().parents[2]
RRF_K = 60
LANG_NAME = {"de": "German", "fr": "French", "it": "Italian"}

PLAN_PROMPT = """You prepare a full-text search over Swiss social insurance law for the exam question below. The \
corpus: federal acts and ordinances (Fedlex), BSV directives with margin numbers (Rz), OAK BV publications and AHV/IV \
leaflets, in {language}. Do not answer the question.

<question>
{question}
</question>

Return JSON only, no other text:
{{"terms": ["..."], "articles": [{{"act": "IVG", "art": "28a"}}], "rz": [{{"doc": "WEL", "rz": "3421.01"}}]}}

- terms: 10 to 25 words or short phrases in {language}, as the law and the directives would write them: the technical \
terms of the topic, their synonyms, compounds and inflected forms (e.g. Hilflosigkeit, Hilflosenentschädigung, \
lebenspraktische Begleitung). No numbers, no act abbreviations.
- articles: up to 10 articles of federal acts or ordinances that most likely hold the rules the question needs, with \
the usual German abbreviation (AHVG, AHVV, IVG, IVV, ELG, ELV, BVG, BVV 2, FZG, FZV, WEFV, UVG, UVV, ATSG, ATSV, \
AVIG, AVIV, EOG, EOV, KVG, KVV, FamZG, FamZV, MVG, ZGB, OR, DBG, ...). "art" is the number with its letter or suffix \
(28a, 21bis); "Anhang 3" for an annex. Only articles you are fairly sure of.
- rz: margin numbers of BSV directives (doc: WEL, WSN, WBB, WML, WVP, RWL, KSIH, KSVI, KSME, KSAB, KSBE, KSH, ...), \
only if you are sure of the number; usually empty."""


def item_text(item: dict) -> str:
    opts = item.get("options") or []
    return "\n".join(x for x in [item.get("context") or "", item.get("question") or "",
                                 "\n".join(f"- {o}" for o in opts)] if x).strip()


def parse_json(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in the reply")
    return json.loads(text[start:end + 1])


async def plan(model, question: str, lang: str) -> dict:
    """Search terms and likely articles / Rz from one model call; an unreadable reply gives an empty plan."""
    reply = await model.generate(PLAN_PROMPT.format(language=LANG_NAME[lang], question=question))
    try:
        out = parse_json(reply.completion)
    except ValueError as e:
        return {"terms": [], "articles": [], "rz": [], "error": str(e), "raw": reply.completion[:2000]}
    return {"terms": [str(t) for t in out.get("terms") or [] if str(t).strip()][:30],
            "articles": [a for a in out.get("articles") or [] if isinstance(a, dict) and a.get("act") and a.get("art")][:10],
            "rz": [r for r in out.get("rz") or [] if isinstance(r, dict) and r.get("doc") and r.get("rz")][:10]}


def terms_match(terms: list[str]) -> str | None:
    """FTS5 expression: every term OR-ed, a phrase for multi-word terms; letters only."""
    parts = []
    for t in terms:
        words = re.findall(r"[^\W\d_]{2,}", t.lower())
        if words:
            parts.append('"' + " ".join(words) + '"')
    return " OR ".join(dict.fromkeys(parts)) or None


def gather(question: str, lang: str, as_of: str, plan_: dict | None = None, per_list: int = 30,
           sources: list[str] | None = None, near: int = 0) -> dict[str, list[dict]]:
    """The ranked lists: question, terms, named and (near > 0) the articles within `near` of each named one."""
    law, plan_ = index(), plan_ or {}
    lists = {"question": law.search(question, lang, as_of, per_list, sources)}
    m = terms_match(plan_.get("terms") or [])
    lists["terms"] = law.search("", lang, as_of, per_list, sources, match=m) if m else []
    named = []
    for a in plan_.get("articles") or []:
        named += law.article(str(a["act"]), str(a["art"]), lang, as_of)
    for r in plan_.get("rz") or []:
        named += law.rz(str(r["doc"]), str(r["rz"]), lang, as_of)
    lists["named"] = named
    if near:
        lists["near"] = [r for a in plan_.get("articles") or []
                         for r in law.near(str(a["act"]), str(a["art"]), lang, as_of, near)]
    return lists


def fuse(lists: dict[str, list[dict]], k: int, weights: dict[str, float] | None = None) -> list[dict]:
    """RRF over the lists, one passage per reference (two versions within the year: the better ranked).
    weights: a factor per list name (default 1)."""
    score, by_pid = Counter(), {}
    for name, rows in lists.items():
        w = (weights or {}).get(name, 1.0)
        for rank, p in enumerate(rows):
            score[p["pid"]] += w / (RRF_K + rank + 1)
            by_pid.setdefault(p["pid"], p)
    out, refs = [], set()
    for pid, _ in score.most_common():
        if by_pid[pid]["ref"] not in refs:
            out.append(by_pid[pid])
            refs.add(by_pid[pid]["ref"])
            if len(out) == k:
                break
    return out


def cited_articles(out: list[dict], lang: str, as_of: str, n: int) -> list[dict]:
    """The n articles most often cited by the top 10 passages and not among them yet."""
    law = index()
    have = {(p["sr"], p["art"]) for p in out if p["source"] == "fedlex"}
    counts = Counter()
    for p in out[:10]:
        for c in find_citations(p["text"]):
            sr = c["sr"] or (p["sr"] if p["source"] == "fedlex" and not c["act"] else None)
            if sr and (sr, c["art"]) not in have:
                counts[(sr, c["art"])] += 1
    return [r for (sr, art), _ in counts.most_common(n) for r in law.article(sr, art, lang, as_of)[-1:]]


def retrieve(question: str, lang: str, as_of: str, plan_: dict | None = None, k: int = 15, per_list: int = 30,
             cited: int = 0, sources: list[str] | None = None, near: int = 0) -> tuple[list[dict], dict]:
    lists = gather(question, lang, as_of, plan_, per_list, sources, near)
    out = fuse(lists, k)
    added = cited_articles(out, lang, as_of, cited) if cited else []
    out += added
    record = {"step": "law_search", "k": k, "as_of": str(as_of), "sources": sources, "near": near, "plan": plan_ or {},
              "lists": {name: [p["ref"] for p in rows] for name, rows in lists.items()},
              "cited": [p["ref"] for p in added], "pids": [p["pid"] for p in out]}
    return out, record


HEADER = ("Passages from Swiss federal law (acts and ordinances, Fedlex) and federal practice (BSV directives, OAK BV, "
          "AHV/IV leaflets), found by a text search for this question, in the version in force in {as_of}. Use them "
          "where they apply and cite them by their reference. The search can miss the decisive rule and can return "
          "unrelated passages: rely on your own knowledge where they do not cover a point.")
SOURCE_NAME = {"fedlex": "Fedlex", "bsv_vollzug": "BSV", "oak_bv": "OAK BV", "ahv_iv_merkblaetter": "Merkblatt AHV/IV"}


def render(passages: list[dict], as_of: str, max_chars: int = 2500, header: str | None = None,
           uncut: frozenset[str] = frozenset()) -> str:
    """The passages as one text block for the prompt, each with its reference, heading, document and validity
    (header: another intro text with {as_of}, for other retrieval methods; uncut: pids never cut)."""
    blocks = []
    for p in passages:
        valid = f"in force {p['valid_from'] or '?'} to {p['valid_to'] or 'today'}"
        doc = (p["title"] if p["source"] == "fedlex" else p["doc"]) or ""
        head = " – ".join(x for x in (p["ref"], p["heading"]) if x)
        text = p["text"] if len(p["text"]) <= max_chars or p["pid"] in uncut else p["text"][:max_chars] + " […]"
        blocks.append(f"### {head}\n({SOURCE_NAME.get(p['source'], p['source'])}: {doc[:150]}; {valid})\n{text}")
    return "\n\n".join([(header or HEADER).format(as_of=as_of), *blocks,
                        "=== End of the passages. The question to answer follows. ==="])


if __name__ == "__main__":
    args, opts = [], {}
    it = iter(sys.argv[1:])
    for a in it:
        if a == "--no-plan":
            opts["no_plan"] = True
        elif a.startswith("--"):
            opts[a[2:]] = next(it)
        else:
            args.append(a)
    items = {json.loads(line)["id"]: json.loads(line) for line in open(ROOT / "benchmark" / "v3" / "items.jsonl")}
    item = items[args[0]]
    if str(item["as_of"]) >= "2025":
        sys.exit("test item (2025): not used for development")
    text = item_text(item)
    p = {}
    if not opts.get("no_plan"):
        from inspect_ai.model import get_model
        from bot import claude_code_model  # noqa: F401
        model = get_model(opts.get("model", "claudecode/haiku"), effort="low")
        p = asyncio.run(plan(model, text, item["lang"]))
    found, rec = retrieve(text, item["lang"], item["as_of"], p, int(opts.get("k", 15)), cited=int(opts.get("cited", 0)))
    print(text[:800], "\n")
    print("solution:", (item.get("answer") or "")[:800], "\n")
    print("plan:", json.dumps(p, ensure_ascii=False), "\n")
    for name, refs in rec["lists"].items():
        print(f"{name}: {refs[:15]}")
    print("\nmerged:")
    for x in found:
        print(f"  {x['ref']} [{x['valid_from']} – {x['valid_to']}] {(x['heading'] or '')[:60]}")
