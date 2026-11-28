"""Check a drafted answer with the symbolic layer: the model maps the question and its draft onto the domain's terms,
Z3 checks them against the rules, and the model revises the draft only if Z3 disagrees or knows more. Every stage goes
into one record, so a run shows where a question went right or wrong (bot/logic/report.py renders it)."""
import importlib
import json

from inspect_ai.model import ChatMessageUser, ContentText

from bot.logic.engine import catalogue, solve

MAP_PROMPT = """You translate a Swiss social insurance exam question into a fixed vocabulary, so that a logic solver \
can check it. You do not answer the question and you do not judge the draft.

Vocabulary (use these names exactly, and only these):
{terms}

Question:
<question>
{question}
</question>

A candidate's draft answer:
<draft>
{draft}
</draft>

Return JSON only, no other text:
{{"in_scope": true or false,
  "cases": [{{"label": "short name of the sub-question or person",
             "facts": {{"term": value}},
             "queries": ["term"],
             "claims": [{{"term": "term", "op": "==", "value": value}}],
             "general": [{{"if": [condition], "then": [condition], "exists": false, "draft_says": true or false or null}}]}}],
  "unmapped": ["what the question or draft relies on that the vocabulary cannot express"]}}

Rules:
- in_scope is false if none of the vocabulary fits; then cases is empty.
- facts: only what the QUESTION states or what follows directly from it, never from the draft. No guesses: leave a term \
out if the question does not settle it. Input terms only, never terms marked derived. Dates as YYYY-MM-DD, amounts as \
plain numbers in francs per the unit of the term's description, enums with one of the listed values, booleans as true or false.
- queries: the terms whose value the question asks for.
- claims: what the DRAFT asserts, one per statement that a term can express, including its value for every query term. \
Operators: ==, !=, >, >=, <, <=. For a statement in a true/false or choice question that describes one concrete case, \
also use claims for what the statement itself says, labelled in a case of its own without the draft's opinion.
- general: only for a statement of a general rule: about everyone in a situation or about what the law allows, with no \
concrete person, amounts or dates. Most questions have none; then leave general empty. Never use it for a person or \
situation the question describes, for a looked-up figure or for the options of a choice between values: those are facts \
and claims. Do not invent facts, queries or claims for a general rule: put it in a case with empty facts. A condition \
looks like a claim, {{"term": ..., "op": ..., "value": ...}}, and may use derived terms.
  - if: every condition the statement relies on, also those it only implies, such as living at home. The engine tests all \
cases that meet them, so a condition left out makes a true statement look false. then: what it says holds for all of them; \
never empty. If the vocabulary cannot express the if or the then, leave the statement out and list it in unmapped.
  - exists: true for "kann", "es gibt", "in manchen Fällen": at least one such case exists. Otherwise false, for "alle", \
"nur", "immer", "kein".
  - Write what the statement literally says, even if you think it is wrong. "Wer X hat, bekommt kein Y" is if X then Y == 0.
  - draft_says: true if the draft holds the statement to be correct, false if it holds it to be wrong, null if it takes no \
position.
- One case per sub-question or situation with different facts."""

REVISE_PROMPT = """A rule engine holding the formalised law checked your draft against the facts it read from the \
question. It found the following:

{findings}

Facts the engine used: {facts}

The rules and amounts come from the law in force and override your memory of the law. Facts were read from the \
question by another program, and amounts the question does not mention count as zero. An example under a general \
statement is a case the engine built to test the statement, not part of the question. Keep your answer on a point only \
if a listed fact plainly misstates the question. Otherwise correct your answer, and recompute everything that depends \
on a corrected value. Write the complete final answer, in the format the question asks for (for a choice question, end with the \
same ANSWER line). Cite the articles the engine names where they support the answer. Do not mention the engine."""


def load_domain(name: str):
    return importlib.import_module(f"bot.logic.{name}").DOMAIN


def parse_json(text: str) -> dict:
    """The JSON object in a model's reply, tolerating fences and surrounding text; raises ValueError."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in the reply")
    return json.loads(text[start:end + 1])


def run_cases(domain, mapping: dict, year: int) -> list[dict]:
    out = []
    for case in mapping.get("cases") or []:
        result = solve(domain, case.get("facts") or {}, year, case.get("queries") or [], case.get("claims") or [],
                       case.get("general") or [])
        out.append({"label": case.get("label"), **result})
    return out


def findings(results: list[dict]) -> list[dict]:
    """What the engine has to tell the draft: claims it contradicts, determined values the draft did not state, and
    general statements it settles against the draft (or on which the draft takes no position)."""
    found = []
    for r in results:
        entailed = {c["claim"].split()[0] for c in r.get("claims") or [] if c["status"] == "entailed"}
        for c in r.get("claims") or []:
            if c["status"] == "contradicted":
                found.append({"case": r["label"], "kind": "contradicted", "statement": c["claim"], "basis": c["basis"]})
        for q in r.get("queries") or []:
            if q["status"] == "determined" and q["query"] not in entailed:
                found.append({"case": r["label"], "kind": "value", "statement": f"{q['query']} = {q['value']}",
                              "basis": q["basis"]})
        for g in r.get("general") or []:
            if g["status"] in ("holds", "fails") and g.get("draft_says") is not (g["status"] == "holds"):
                found.append({"case": r["label"], "kind": g["status"], "statement": g["statement"], "basis": g["basis"],
                              "example": g.get("example"), "values": g.get("values"), "draft_says": g.get("draft_says")})
    return found


def describe(found: list[dict]) -> str:
    lines = []
    for f in found:
        head = {"contradicted": "Your draft is contradicted", "value": "The law gives"}.get(f["kind"])
        if head is None:
            head = f"This general statement is {'true' if f['kind'] == 'holds' else 'false'}"
            if f.get("draft_says") is not None:
                head += f" (your draft says {'true' if f['draft_says'] else 'false'})"
        lines.append(f"- {f['case']}: {head}: {f['statement']}")
        if f.get("example"):
            lines.append(f"  - Example case: {json.dumps(f['example'], ensure_ascii=False)}, which gives "
                         f"{json.dumps(f['values'], ensure_ascii=False)}")
        for b in f["basis"]:
            if "rule" in b:
                sets = f" (here: {b['sets']})" if b.get("sets") else ""
                lines.append(f"  - {b['source']}: {b['text']}{sets}")
    return "\n".join(lines)


async def check(model, messages, question, draft: str, domain_name: str) -> tuple[str | None, dict]:
    """Returns the revised answer (None: keep the draft) and the record of this check."""
    record = {"step": "logic_check", "domain": domain_name, "draft": draft, "outcome": None}
    domain = load_domain(domain_name)
    prompt = MAP_PROMPT.format(terms=catalogue(domain), question=question.text, draft=draft)
    reply = await model.generate([ChatMessageUser(content=prompt)])
    record["map_reply"] = reply.completion
    try:
        mapping = parse_json(reply.completion)
    except ValueError as e:
        record.update(outcome="map_failed", error=str(e))
        return None, record
    record["mapping"] = mapping
    if not mapping.get("in_scope") or not mapping.get("cases"):
        record["outcome"] = "out_of_scope"
        return None, record
    try:
        year = int(str(question.as_of)[:4])
        results = run_cases(domain, mapping, year)
    except Exception as e:  # a bad mapping must not stop the answer; the record shows it
        record.update(outcome="solver_error", error=f"{type(e).__name__}: {e}")
        return None, record
    record["results"] = results
    found = findings(results)
    record["findings"] = found
    if not found:
        record["outcome"] = "kept_draft"
        return None, record
    facts = json.dumps({r["label"]: r["facts_used"] for r in results}, ensure_ascii=False)
    revise = REVISE_PROMPT.format(findings=describe(found), facts=facts)
    # one user message: the claudecode provider takes single-turn prompts only
    asked = messages[-1].content if isinstance(messages[-1].content, list) else [ContentText(text=messages[-1].content)]
    follow_up = ContentText(text=f"\n\nYour draft answer:\n<draft>\n{draft}\n</draft>\n\n{revise}")
    output = await model.generate([*messages[:-1], ChatMessageUser(content=[*asked, follow_up])])
    record.update(outcome="revised", revise_prompt=revise, final=output.completion)
    return output, record
