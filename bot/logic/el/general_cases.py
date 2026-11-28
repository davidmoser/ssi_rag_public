"""General statements on the EL rules, written by hand, no model calls: uv run bot/logic/el/general_cases.py

Tests what Z3 does with a statement in the mapping's format. Whether Haiku writes such statements is a separate question.
Exits 1 if a status differs from what is expected here.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))
from bot.logic.check import MAP_PROMPT, describe, findings, load_domain, run_cases  # noqa: E402
from bot.logic.engine import catalogue, solve  # noqa: E402


def c(term, op, value):
    return {"term": term, "op": op, "value": value}


CASES = [
    # (label, year, statement, expected status)
    ("2025 1-a: with a surplus no illness costs are reimbursed", 2025,
     {"if": [c("income_surplus", ">", 0)], "then": [c("illness_reimbursed", "==", 0)]}, "fails"),
    ("Art. 14 Abs. 6 ELG: with a surplus, costs can be reimbursed", 2025,
     {"exists": True, "if": [c("income_surplus", ">", 0)], "then": [c("illness_reimbursed", ">", 0)]}, "holds"),
    ("With a surplus there is no annual EL", 2025,
     {"if": [c("income_surplus", ">", 0)], "then": [c("annual_el", "==", 0)]}, "holds"),
    ("Some case has a surplus and an annual EL", 2025,
     {"exists": True, "if": [c("income_surplus", ">", 0)], "then": [c("annual_el", ">", 0)]}, "fails"),
    ("No costs, no reimbursement", 2025,
     {"if": [c("illness_costs", "==", 0)], "then": [c("illness_reimbursed", "==", 0)]}, "holds"),
    ("2023 2: property costs count only up to the gross yield", 2023,
     {"then": [c("property_costs", "<=", 0)], "if": [c("property_gross_yield", "==", 0)]}, "holds"),
    ("2023 2: mortgage debts are deducted at most up to the value of the property", 2023,
     {"if": [c("property_self_occupied", "==", False), c("mortgage_debt", ">", 100000), c("property_value", "==", 100000)],
      "then": [c("property_net_counted", "==", 0)]}, "holds"),
    ("Heirs repay nothing from an estate up to 40 000", 2025,
     {"if": [c("estate_net_value", "<=", 40000)], "then": [c("repay_heirs_amount", "==", 0)]}, "holds"),
    ("Heirs always repay something from an estate above 40 000", 2025,
     {"if": [c("estate_net_value", ">", 40000)], "then": [c("repay_heirs_amount", ">", 0)]}, "fails"),
    ("Impossible if part: a surplus and no surplus", 2025,
     {"if": [c("income_surplus", ">", 0), c("income_surplus", "==", 0)], "then": [c("annual_el", "==", 0)]}, "vacuous"),
]


def main() -> int:
    domain = load_domain("el")
    wrong = 0
    for label, year, statement, expected in CASES:
        g = solve(domain, {}, year, general=[statement])["general"][0]
        ok = g["status"] == expected
        wrong += not ok
        print(f"{'pass' if ok else 'FAIL'} {g['status']:8} {label}")
        if g.get("example"):
            print(f"     example {g['example']} gives {g['values']}")
        sources = list(dict.fromkeys(b["source"] for b in g.get("basis") or [] if "source" in b))
        if sources:
            print(f"     on {'; '.join(sources)}")

    # the way through check.py: the draft's view decides whether a settled statement becomes a finding
    assert "general" in MAP_PROMPT.format(terms=catalogue(domain), question="q", draft="d")
    statement = CASES[0][2]
    mapping = {"cases": [{"label": "1-a", "general": [{**statement, "draft_says": says}]} for says in (True, False, None)]}
    found = [findings([r]) for r in run_cases(domain, mapping, 2025)]
    assert [len(f) for f in found] == [1, 0, 1], found
    assert "false (your draft says true)" in describe(found[0]) and "Art. 14 Abs. 6 ELG" in describe(found[0]), describe(found[0])
    print(f"\n{len(CASES) - wrong} of {len(CASES)} as expected; findings through check.py fine")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
