"""Readable reports of what the symbolic layer did for each question: the question, the draft, how it was mapped onto
terms, what Z3 said and on which articles, and the final answer.

From trials on past papers (bot/logic/trial.py writes these itself), or from a benchmark run:
    uv run bot/logic/report.py <run.eval> <output folder>
"""
import json
import sys
from pathlib import Path


def _json(value) -> str:
    return "```json\n" + json.dumps(value, ensure_ascii=False, indent=1) + "\n```"


def _basis(basis: list[dict]) -> list[str]:
    lines = []
    for b in basis:
        if "rule" in b:
            sets = f" → {json.dumps(b['sets'], ensure_ascii=False)}" if b.get("sets") else ""
            lines.append(f"  - {b['source']}: {b['text']}{sets}")
        elif "fact" in b:
            lines.append(f"  - fact: {b['fact']} = {b['value']}")
        else:
            lines.append(f"  - calendar: {b['derived']}")
    return lines


def _results(results: list[dict]) -> list[str]:
    lines = []
    for r in results:
        lines += [f"\n**{r['label']}**: {r['status']}, {r['rules_in_force']} rules in force, "
                  f"facts used: {json.dumps(r['facts_used'], ensure_ascii=False)}"]
        if r.get("facts_rejected"):
            lines.append(f"- REJECTED facts: {json.dumps(r['facts_rejected'], ensure_ascii=False)}")
        if r["status"] == "inconsistent":
            lines += ["- facts and rules conflict, on:", *_basis(r["basis"])]
        for q in r.get("queries") or []:
            value = q.get("value", q.get("reason", q.get("example_values")))
            lines.append(f"- query {q['query']}: **{q['status']}** {value}")
            if q.get("assumed_absent"):
                lines.append(f"  - assuming zero: {', '.join(q['assumed_absent'])}")
            if q.get("undecided_inputs"):
                lines.append(f"  - would be decided by: {', '.join(q['undecided_inputs'])}")
            lines += _basis(q.get("basis") or [])
        for c in r.get("claims") or []:
            lines.append(f"- claim {c['claim']}: **{c['status']}** {c.get('reason', '')}")
            if c.get("assumed_absent"):
                lines.append(f"  - assuming zero: {', '.join(c['assumed_absent'])}")
            if c.get("undecided_inputs"):
                lines.append(f"  - would be decided by: {', '.join(c['undecided_inputs'])}")
            lines += _basis(c.get("basis") or [])
        for g in r.get("general") or []:
            lines.append(f"- general: {g['statement']}: **{g['status']}** {g.get('reason', '')}"
                         f" (draft says: {g.get('draft_says')})")
            if g.get("example"):
                lines.append(f"  - example: {json.dumps(g['example'], ensure_ascii=False)}, "
                             f"gives {json.dumps(g['values'], ensure_ascii=False)}")
            lines += _basis(g.get("basis") or [])
    return lines


def render(title: str, question: str, record: dict, expected: str | None = None, score=None) -> str:
    """One question as Markdown. `record` is the logic_check entry of the bot trace."""
    out = [f"# {title}", f"\nOutcome: **{record.get('outcome')}**" + (f", score {score}" if score is not None else "")]
    if record.get("error"):
        out.append(f"\nError: {record['error']}")
    out += ["\n## Question\n", question]
    if expected:
        out += ["\n## Official solution\n", expected]
    out += ["\n## Draft\n", record.get("draft") or ""]
    mapping = record.get("mapping")
    out += ["\n## Mapping onto terms\n", _json(mapping) if mapping else "(no mapping)\n\n" + (record.get("map_reply") or "")]
    if mapping and mapping.get("unmapped"):
        out += ["\nCould not be expressed: " + "; ".join(str(u) for u in mapping["unmapped"])]
    if record.get("results"):
        out += ["\n## What Z3 said", *_results(record["results"])]
    if record.get("final"):
        out += ["\n## Sent back to the model\n", record.get("revise_prompt") or "", "\n## Final answer\n", record["final"]]
    return "\n".join(out) + "\n"


def summary_row(name: str, record: dict, score=None) -> dict:
    counts = {"contradicted": 0, "entailed": 0, "open": 0, "determined": 0, "inconsistent": 0, "rejected_facts": 0,
              "holds": 0, "fails": 0}
    for r in record.get("results") or []:
        counts["inconsistent"] += r["status"] == "inconsistent"
        counts["rejected_facts"] += len(r.get("facts_rejected") or {})
        for x in (r.get("claims") or []) + (r.get("queries") or []) + (r.get("general") or []):
            if x["status"] in counts:
                counts[x["status"]] += 1
    return {"name": name, "outcome": record.get("outcome"), "score": score, **counts}


def write_index(folder: Path, rows: list[dict]):
    keys = ["outcome", "score", "determined", "entailed", "contradicted", "holds", "fails", "open", "inconsistent", "rejected_facts"]
    lines = ["| Question | " + " | ".join(keys) + " |", "|---|" + "---|" * len(keys)]
    for r in rows:
        lines.append(f"| [{r['name']}]({r['name']}.md) | " + " | ".join(str(r[k]) if r[k] is not None else "" for k in keys) + " |")
    (folder / "index.md").write_text("\n".join(lines) + "\n")


def from_log(log_path: str, out: str):
    from inspect_ai.log import read_eval_log
    folder = Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for s in read_eval_log(log_path).samples:
        record = next((t for t in s.metadata.get("bot_trace") or [] if t.get("step") == "logic_check"), None)
        if record is None:
            continue
        name = str(s.id).replace(":", "_").replace("/", "_")
        score = next(iter(s.scores.values())).value if s.scores else None
        (folder / f"{name}.md").write_text(render(str(s.id), str(s.input), record, str(s.target), score))
        rows.append(summary_row(name, record, score))
    write_index(folder, rows)
    print(f"{len(rows)} reports in {folder}")


if __name__ == "__main__":
    from_log(sys.argv[1], sys.argv[2])
