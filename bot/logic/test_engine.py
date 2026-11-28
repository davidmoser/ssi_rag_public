"""Tests of the engine on a toy domain, no model calls: uv run bot/logic/test_engine.py"""
import sys
from pathlib import Path

import z3

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from bot.logic.engine import Derivation, Domain, Rule, Term, maximum, minimum, round_up, solve  # noqa: E402

TERMS = {t.name: t for t in [
    Term("household", "enum", "household", values=["single", "couple"]),
    Term("rent", "money", "rent paid"),
    Term("start", "date", "start date"),
    Term("wheelchair", "bool", "needs a wheelchair"),
    Term("start_year", "int", "year of the start date", input=False),
    Term("cap", "money", "rent ceiling", input=False),
    Term("allowed", "money", "rent allowed", input=False),
    Term("share", "money", "rounded third of the rent", input=False),
]}


def rule_cap(V, year):
    base = 10000 if year < 2025 else 12000
    single, couple = z3.Implies(V.is_("household", "single"), V["cap"] == base), \
        z3.Implies(V.is_("household", "couple"), V["cap"] == base + 2000)
    return [single, couple]


RULES = [
    Rule("cap", "Art. 1 Toy", "The ceiling depends on the household.", rule_cap, ["cap"]),
    Rule("wheelchair", "Art. 2 Toy", "No exception below; only tests a bool in a claim.",
         lambda V, y: z3.Implies(V["wheelchair"], V["cap"] >= 0)),
    Rule("allowed", "Art. 3 Toy", "Rent counts up to the ceiling.",
         lambda V, y: V["allowed"] == minimum(V["rent"], V["cap"]), ["allowed"]),
    Rule("share", "Art. 4 Toy", "A third, rounded up to the franc.",
         lambda V, y: V["share"] == round_up(maximum(V["allowed"], z3.RealVal(0)) / 3), ["share"]),
    Rule("old", "Art. 5 Toy", "Only until 2020.", lambda V, y: None if y > 2020 else V["rent"] >= 0),
]
DERIVATIONS = [Derivation("start_year", ["start"], lambda d: int(str(d)[:4]), "calendar")]
TOY = Domain("toy", TERMS, RULES, DERIVATIONS)


def test_value_and_basis():
    r = solve(TOY, {"household": "single", "rent": 15000}, 2025, queries=["allowed", "share"])
    assert r["status"] == "consistent" and r["rules_in_force"] == 4, r
    allowed, share = r["queries"]
    assert allowed["status"] == "determined" and allowed["value"] == 12000.0, allowed
    assert share["value"] == 4000.0, share
    sources = [b.get("source") for b in allowed["basis"]]
    assert "Art. 1 Toy" in sources and "Art. 3 Toy" in sources, sources
    assert "Art. 4 Toy" not in sources, sources                    # the core leaves out what the result does not need
    assert {"allowed": 12000.0} in [b.get("sets") for b in allowed["basis"]], allowed["basis"]


def test_year_changes_result():
    r = solve(TOY, {"household": "couple", "rent": 15000}, 2024, queries=["allowed"])
    assert r["queries"][0]["value"] == 12000.0, r


def test_rounding_exact():
    r = solve(TOY, {"household": "single", "rent": 1000}, 2025, queries=["share"])
    assert r["queries"][0]["value"] == 334.0, r


def test_claims():
    r = solve(TOY, {"household": "single", "rent": 15000}, 2025, claims=[
        {"term": "allowed", "value": 12000}, {"term": "allowed", "value": 15000},
        {"term": "allowed", "op": "<=", "value": 13000}, {"term": "wheelchair", "value": True},
        {"term": "nonsense", "value": 1}, {"term": "household", "op": ">", "value": "single"}])
    got = [c["status"] for c in r["claims"]]
    assert got == ["entailed", "contradicted", "entailed", "open", "rejected", "rejected"], got
    assert any(b.get("source") == "Art. 1 Toy" for b in r["claims"][1]["basis"]), r["claims"][1]


def test_open_names_missing_facts():
    r = solve(TOY, {"rent": 15000}, 2025, queries=["allowed"])
    q = r["queries"][0]
    assert q["status"] == "open" and q["undecided_inputs"] == ["household"], q


def test_inconsistent_names_conflict():
    domain = Domain("toy", TERMS, RULES + [Rule("clash", "Art. 6 Toy", "Conflict.", lambda V, y: V["cap"] == 1)])
    r = solve(domain, {"household": "single", "rent": 15000}, 2025, queries=["allowed"])
    assert r["status"] == "inconsistent", r
    assert {b.get("source") for b in r["basis"] if "source" in b} == {"Art. 1 Toy", "Art. 6 Toy"}, r


def test_rejected_facts_and_derivation():
    r = solve(TOY, {"nonsense": 1, "cap": 5, "household": "triple", "start": "2025-03-01"}, 2025, queries=["start_year"])
    assert set(r["facts_rejected"]) == {"nonsense", "cap", "household"}, r
    assert r["queries"][0]["value"] == 2025, r


def test_absent_settles_open_and_is_reported():
    terms = {**TERMS, "rent": Term("rent", "money", "rent paid", absent=0)}
    domain = Domain("toy", terms, RULES, DERIVATIONS)
    r = solve(domain, {"household": "single"}, 2025, queries=["allowed"], claims=[{"term": "allowed", "value": 5}])
    q, c = r["queries"][0], r["claims"][0]
    assert q["status"] == "determined" and q["value"] == 0.0 and q["assumed_absent"] == ["rent"], q
    assert c["status"] == "contradicted", c
    r = solve(domain, {"household": "single", "rent": 100}, 2025, queries=["allowed"])
    assert "assumed_absent" not in r["queries"][0], r                  # stated facts need no assumption
    r = solve(domain, {"rent": 13000}, 2025, queries=["allowed"])
    assert r["queries"][0]["status"] == "open", r                      # terms without `absent` still stay open


def test_second_pass_needs_facts():
    terms = {**TERMS, "rent": Term("rent", "money", "rent paid", absent=0)}
    r = solve(Domain("toy", terms, RULES, DERIVATIONS), {}, 2025, queries=["allowed"])
    assert r["queries"][0]["status"] == "open", r


def general(*statements, facts=None, year=2025):
    return solve(TOY, facts or {}, year, general=list(statements))["general"]


def cond(term, op, value):
    return {"term": term, "op": op, "value": value}


def test_general_holds_with_rules():
    g = general({"if": [cond("household", "==", "single")], "then": [cond("allowed", "<=", 12000)]})[0]
    assert g["status"] == "holds", g
    assert {b.get("source") for b in g["basis"]} >= {"Art. 1 Toy", "Art. 3 Toy"}, g


def test_general_fails_with_example():
    g = general({"if": [cond("household", "==", "single")], "then": [cond("allowed", "==", 0)]})[0]
    assert g["status"] == "fails", g
    assert g["example"]["rent"] > 0 and g["values"]["allowed"] > 0, g
    assert any(b.get("source") == "Art. 3 Toy" for b in g["basis"]), g


def test_general_ignores_no_negative_amounts():
    # a negative rent would break this, but is no real case
    g = general({"if": [cond("household", "==", "single")], "then": [cond("allowed", ">=", 0)]})[0]
    assert g["status"] == "holds", g


def test_general_exists():
    yes = general({"exists": True, "if": [cond("household", "==", "couple")], "then": [cond("allowed", ">", 12000)]})[0]
    no = general({"exists": True, "if": [cond("household", "==", "single")], "then": [cond("allowed", ">", 12000)]})[0]
    assert yes["status"] == "holds" and yes["example"]["rent"] > 12000, yes
    assert no["status"] == "fails" and any(b.get("source") == "Art. 1 Toy" for b in no["basis"]), no


def test_general_vacuous():
    g = general({"if": [cond("household", "==", "single"), cond("cap", ">", 12000)], "then": [cond("allowed", "==", 0)]})[0]
    assert g["status"] == "vacuous", g


def test_general_open_when_rules_leave_result_free():
    # no rule sets the term `free`: it has examples either way, but that shows a gap in the rules, not that the statement is false
    terms = {**TERMS, "free": Term("free", "money", "set by no rule", input=False)}
    r = solve(Domain("toy", terms, RULES, DERIVATIONS), {}, 2025, general=[{"then": [cond("free", "==", 5)]}])
    assert r["general"][0]["status"] == "open", r


def test_general_rejected_and_uses_facts():
    bad, good = general({"then": [cond("nonsense", "==", 1)]}, {"if": [], "then": [cond("allowed", "<=", 14000)]},
                        facts={"household": "couple"})
    assert bad["status"] == "rejected", bad
    assert good["status"] == "holds", good


def test_general_no_zero_assumption():
    terms = {**TERMS, "rent": Term("rent", "money", "rent paid", absent=0)}
    r = solve(Domain("toy", terms, RULES, DERIVATIONS), {"household": "single"}, 2025,
              general=[{"then": [cond("allowed", "==", 0)]}])
    assert r["general"][0]["status"] == "fails", r


if __name__ == "__main__":
    tests = [f for n, f in sorted(globals().items()) if n.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(f"{len(tests)} passed")
