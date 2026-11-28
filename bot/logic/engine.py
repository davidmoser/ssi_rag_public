"""Symbolic layer: rules of law as Z3 constraints over a fixed vocabulary of terms, checked against the facts of a case.

A domain (e.g. bot/logic/el) has
- terms: the vocabulary. Inputs are facts of the case; the others are derived by rules.
- rules: each one cites its source and returns Z3 constraints for a given year (or None if not in force that year).
- derivations: calendar helpers in plain Python (Z3 has no calendar), run on the given facts before solving.

`solve()` asks Z3 four kinds of things and always says which rules and facts the result rests on (the unsat core):
- consistency: can the facts and the rules hold together? If not: `inconsistent`, with the conflicting rules and facts.
- query (a term): does the law fix its value? `determined` with the value, or `open` with the inputs that would decide it.
- claim (term op value): `entailed` (its negation is impossible), `contradicted` (it is impossible) or `open`.
- general statement (if conditions, then conditions, about all cases or about some case): Z3 searches every case the facts
  leave possible. `holds`, `fails` with a concrete example, `vacuous` (no case meets the if part) or `open`. See `Problem.general`.

Terms are Z3 Real (`money`, `real`), Int (`int`, `date` as days since 0001-01-01), Bool (`bool`) or an index into a list of
values (`enum`, see `V.is_`). Solving is exact: rationals, no floats.
"""
from dataclasses import dataclass, field
import time
from datetime import date
from fractions import Fraction
from typing import Callable

import z3

TIMEOUT_MS = 5000
EXAMPLE_SECONDS = 20                    # time to simplify the example of a general statement
TYPES = {"money", "real", "int", "date", "bool", "enum"}


@dataclass
class Term:
    name: str
    type: str
    desc: str                           # what it means, for the model that maps questions onto terms
    input: bool = True                  # a fact of the case (True) or derived by rules (False)
    values: list[str] | None = None     # enum only
    tol: float = 0.005                  # equality claims on money/real hold within this distance
    absent: object = None               # value if the case does not mention this input and a result would stay open
    signed: bool = False                # money or real that can really be below zero


@dataclass
class Rule:
    id: str
    source: str                         # e.g. "Art. 10 Abs. 1 Bst. a Ziff. 1 ELG"
    text: str                           # the rule in one sentence
    build: Callable                     # build(V, year) -> constraint, list of constraints or None
    defines: list[str] = field(default_factory=list)  # terms this rule sets, for the calculation table


@dataclass
class Derivation:
    term: str
    inputs: list[str]
    fn: Callable                        # fn(*input values) -> value; runs when all inputs are known
    source: str


@dataclass
class Domain:
    name: str
    terms: dict[str, Term]
    rules: list[Rule]
    derivations: list[Derivation] = field(default_factory=list)


def to_days(value) -> int:
    return value.toordinal() if isinstance(value, date) else date.fromisoformat(str(value)).toordinal()


def from_days(days: int) -> str:
    return date.fromordinal(days).isoformat()


class V:
    """The Z3 variables of one solve: V["term"]; V.is_("term", "value") for enums; V.date("2025-01-01") for constants."""

    def __init__(self, terms: dict[str, Term]):
        self.terms = terms
        self.vars = {}
        for t in terms.values():
            if t.type not in TYPES:
                raise ValueError(f"term {t.name}: unknown type {t.type}")
            make = {"money": z3.Real, "real": z3.Real, "bool": z3.Bool}.get(t.type, z3.Int)
            self.vars[t.name] = make(t.name)

    def __getitem__(self, name):
        return self.vars[name]

    def is_(self, name, value):
        return self.vars[name] == self.terms[name].values.index(value)

    @staticmethod
    def date(value):
        return z3.IntVal(to_days(value))

    def bounds(self):
        return [z3.And(self.vars[t.name] >= 0, self.vars[t.name] < len(t.values))
                for t in self.terms.values() if t.type == "enum"]


# Helpers for rules. All are linear as long as the step is a constant.
def minimum(a, b):
    return z3.If(a <= b, a, b)


def maximum(a, b):
    return z3.If(a >= b, a, b)


def round_down(x, step=1):
    return z3.ToReal(z3.ToInt(x / step)) * step


def round_up(x, step=1):
    return -round_down(-x, step)


def round_nearest(x, step=1):
    return z3.ToReal(z3.ToInt(x / step + z3.RealVal("1/2"))) * step


def _constant(term: Term, value):
    """The Z3 constant of a value given for a term; raises ValueError if it does not fit the term's type."""
    if term.type == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"expected true or false, got {value!r}")
        return z3.BoolVal(value)
    if term.type == "enum":
        if value not in term.values:
            raise ValueError(f"expected one of {term.values}, got {value!r}")
        return z3.IntVal(term.values.index(value))
    if term.type == "date":
        return z3.IntVal(to_days(value))
    if term.type == "int":
        return z3.IntVal(int(value))
    return z3.RealVal(str(Fraction(str(value))))


def _read(term: Term, val):
    """A value in a Z3 model as plain Python."""
    if term.type == "bool":
        return z3.is_true(val)
    if term.type == "enum":
        return term.values[val.as_long()]
    if term.type == "date":
        return from_days(val.as_long()) if val.as_long() > 0 else None  # a date no constraint touches
    if term.type == "int":
        return val.as_long()
    return round(float(val.as_fraction()), 2)


def _solver():
    s = z3.Solver()
    s.set("timeout", TIMEOUT_MS)
    return s


class Problem:
    """Facts and rules of one case, each behind its own named switch, so a result can name what it rests on."""

    def __init__(self, domain: Domain, facts: dict, year: int):
        self.domain, self.year = domain, year
        self.v = V(domain.terms)
        self.parts: dict[str, object] = {}      # label -> constraint
        self.rejected: dict[str, str] = {}      # facts that could not be used, with the reason
        self.facts: dict[str, object] = {}
        self.background = self.v.bounds()
        for name, value in facts.items():
            term = domain.terms.get(name)
            if term is None:
                self.rejected[name] = "unknown term"
            elif not term.input:
                self.rejected[name] = "derived by rules, not a fact"
            else:
                try:
                    self.parts[f"fact:{name}"] = self.v[name] == _constant(term, value)
                    self.facts[name] = value
                except (ValueError, ZeroDivisionError) as e:
                    self.rejected[name] = str(e)
        for d in domain.derivations:
            if all(i in self.facts for i in d.inputs):
                value = d.fn(*[self.facts[i] for i in d.inputs])
                if value is not None:
                    self.parts[f"derived:{d.term}"] = self.v[d.term] == _constant(domain.terms[d.term], value)
        self.rules = {}
        for r in domain.rules:
            built = r.build(self.v, year)
            if built is None:
                continue
            self.rules[r.id] = r
            self.parts[f"rule:{r.id}"] = z3.And(built) if isinstance(built, list) else built

    def check(self, extra=None):
        """(z3 result, solver) for all parts, plus an extra constraint if given; parts are tracked for the core."""
        s = _solver()
        s.add(self.background)
        if extra is not None:
            s.add(extra)
        for label, constraint in self.parts.items():
            s.assert_and_track(constraint, label)
        return s.check(), s

    def core(self, solver, extra=None) -> list[str]:
        """A small set of labels that alone give unsat: Z3's core, then each label dropped if unsat holds without it."""
        labels = [str(c) for c in solver.unsat_core()]
        for label in list(labels):
            s = _solver()
            s.add(self.background)
            if extra is not None:
                s.add(extra)
            s.add([self.parts[x] for x in labels if x != label])
            if s.check() == z3.unsat:
                labels.remove(label)
        return labels

    def basis(self, labels: list[str], model=None) -> list[dict]:
        """The rules and facts behind a result, in rule order, with the values of the terms each rule sets."""
        out = []
        for label in labels:
            kind, name = label.split(":", 1)
            if kind == "fact":
                out.append({"fact": name, "value": self.facts[name]})
            elif kind == "derived":
                out.append({"derived": name})
            else:
                r = self.rules[name]
                row = {"rule": r.id, "source": r.source, "text": r.text}
                if model is not None and r.defines:
                    row["sets"] = {t: _read(self.domain.terms[t], model.eval(self.v[t], model_completion=True))
                                   for t in r.defines}
                out.append(row)
        return out

    def query(self, name: str, model) -> dict:
        term = self.domain.terms[name]
        val = model.eval(self.v[name], model_completion=True)
        other = self.v[name] != val
        result, solver = self.check(other)
        if result == z3.unsat:
            core = self.core(solver, other)
            return {"query": name, "status": "determined", "value": _read(term, val), "basis": self.basis(core, model)}
        if result == z3.sat:
            return {"query": name, "status": "open", "example_values": [_read(term, val), _read(term, solver.model().eval(self.v[name], model_completion=True))],
                    "undecided_inputs": self.undecided(model, solver.model())}
        return {"query": name, "status": "unknown", "reason": solver.reason_unknown()}

    def undecided(self, a, b) -> list[str]:
        """Inputs not given whose values differ between two solutions: the facts that would help decide."""
        out = []
        for t in self.domain.terms.values():
            if t.input and t.name not in self.facts:
                x, y = (m.eval(self.v[t.name], model_completion=True) for m in (a, b))
                if not z3.is_true(z3.simplify(x == y)):
                    out.append(t.name)
        return out

    def condition(self, name: str, op: str, value, exact: bool = False):
        """`term op value` as a Z3 expression; raises ValueError if it does not fit the term. Equality on an amount holds
        within the term's tolerance, unless `exact`."""
        term = self.domain.terms[name]
        constant = _constant(term, value)
        var = self.v[name]
        if op == "==" and term.type in ("money", "real") and not exact:
            tol = z3.RealVal(str(Fraction(str(term.tol))))
            return z3.And(var >= constant - tol, var <= constant + tol)
        ops = {"==": var == constant, "!=": var != constant}
        if term.type not in ("bool", "enum"):
            ops.update({">": var > constant, ">=": var >= constant, "<": var < constant, "<=": var <= constant})
        if op not in ops:
            raise ValueError(f"operator {op} not usable on {term.type}")
        return ops[op]

    def claim(self, claim: dict, model) -> dict:
        name, op, value = claim["term"], claim.get("op", "=="), claim["value"]
        row = {"claim": f"{name} {op} {value}"}
        try:
            expr = self.condition(name, op, value)
        except (ValueError, ZeroDivisionError) as e:
            return {**row, "status": "rejected", "reason": str(e)}
        # the claim itself impossible: contradicted; its negation impossible: entailed
        result, solver = self.check(expr)
        if result == z3.unsat:
            return {**row, "status": "contradicted", "basis": self.basis(self.core(solver, expr), model)}
        negated = z3.Not(expr)
        result2, solver2 = self.check(negated)
        if result2 == z3.unsat:
            return {**row, "status": "entailed", "basis": self.basis(self.core(solver2, negated), model)}
        if z3.unknown in (result, result2):
            return {**row, "status": "unknown"}
        return {**row, "status": "open", "undecided_inputs": self.undecided(solver.model(), solver2.model())}

    def plausible(self):
        """What a real case has but the rules do not say: no negative amounts, counts or dates."""
        return [self.v[t.name] >= 0 for t in self.domain.terms.values()
                if (t.type in ("money", "real") and not t.signed) or (t.input and t.type in ("int", "date"))]

    def example(self, extra):
        """A simple case with `extra`: as many inputs as possible at zero, false or their first value, other amounts in
        whole francs.
        Returns the Z3 model."""
        s = _solver()
        s.add(*self.background, extra, *self.parts.values())
        if s.check() != z3.sat:
            return None
        deadline = time.monotonic() + EXAMPLE_SECONDS
        free = [t for t in self.domain.terms.values() if t.input and t.name not in self.facts]

        def keep(constraint):
            s.push()
            s.add(constraint)
            if time.monotonic() < deadline and s.check() == z3.sat:
                return True
            s.pop()
            return False

        for t in free:
            if t.type == "bool":
                keep(z3.Not(self.v[t.name]))
            else:
                keep(self.v[t.name] == 0)
        if s.check() != z3.sat:
            return None
        for t in free:
            if t.type in ("money", "real"):
                value = s.model().eval(self.v[t.name], model_completion=True).as_fraction()
                if value.denominator != 1:
                    keep(self.v[t.name] == value.numerator // value.denominator + 1)
        return s.model() if s.check() == z3.sat else None

    def shown(self, model, labels: list[str]) -> dict:
        """The inputs of an example worth showing: amounts and flags that are set, and what the rules it rests on read."""
        used = set()
        for label in labels:
            used |= {str(x) for x in z3.z3util.get_vars(self.parts[label])}
        out = {}
        for t in self.domain.terms.values():
            if not t.input:
                continue
            val = model.eval(self.v[t.name], model_completion=True)
            value = _read(t, val)
            if value is not None and (t.name in used or (t.type in ("money", "real", "int", "bool") and value not in (0, False))):
                out[t.name] = value
        return out

    def general(self, statement: dict) -> dict:
        """A statement about all cases: whoever meets `if` also meets `then`. With `exists`: some case meets both.
        Z3 searches for a case that breaks the statement, on top of the facts of the case and with no amount assumed zero.

        `holds`: no such case exists, the core names the rules. `fails`: a concrete example, in which the rules force the
        opposite; the core names the rules. `vacuous`: no case meets `if`. `open`: there is a possible example, but the rules
        leave its result free, so a gap in the rules could be all it shows."""
        exists = bool(statement.get("exists"))
        conditions = {"if": statement.get("if") or [], "then": statement.get("then") or []}
        words = {k: " and ".join(f"{c.get('term')} {c.get('op', '==')} {c.get('value')}" for c in v) for k, v in conditions.items()}
        row = {"statement": (f"some case: {' and '.join(x for x in words.values() if x)}" if exists
                             else f"if {words['if'] or 'any case'} then {words['then']}")}
        if not conditions["then"]:
            return {**row, "status": "rejected", "reason": "no then conditions"}
        try:
            # the if part exact: a tolerance there would let in cases the statement does not speak of
            premise, conclusion = (z3.And([self.condition(c["term"], c.get("op", "=="), c["value"], exact=k == "if") for c in conditions[k]])
                                   for k in ("if", "then"))
        except (ValueError, ZeroDivisionError, KeyError) as e:
            return {**row, "status": "rejected", "reason": f"{type(e).__name__}: {e}"}
        real = z3.And(self.plausible() + [premise])
        result, solver = self.check(real)
        if result == z3.unsat:
            return {**row, "status": "vacuous", "basis": self.basis(self.core(solver, real))}
        if result != z3.sat:
            return {**row, "status": "unknown"}
        # the case that would settle it: for `exists` one meeting the statement, otherwise one breaking it
        wanted, opposite = (conclusion, z3.Not(conclusion)) if exists else (z3.Not(conclusion), conclusion)
        search = z3.And(real, wanted)
        result, solver = self.check(search)
        if result == z3.unsat:
            core = self.core(solver, search)
            return {**row, "status": "fails" if exists else "holds", "basis": self.basis(core)}
        if result != z3.sat:
            return {**row, "status": "unknown"}
        model = self.example(search) or solver.model()
        inputs = [self.v[t.name] == model.eval(self.v[t.name], model_completion=True)
                  for t in self.domain.terms.values() if t.input]
        forced = z3.And(inputs + [premise, opposite])
        result, solver = self.check(forced)
        values = {str(c["term"]): _read(self.domain.terms[c["term"]], model.eval(self.v[c["term"]], model_completion=True))
                  for k in ("if", "then") for c in conditions[k]}
        if result != z3.unsat:
            return {**row, "status": "open" if result == z3.sat else "unknown", "example": self.shown(model, []), "values": values}
        core = self.core(solver, forced)
        return {**row, "status": "holds" if exists else "fails", "example": self.shown(model, core),
                "values": values, "basis": self.basis(core, model)}


def solve(domain: Domain, facts: dict, year: int, queries: list[str] = (), claims: list[dict] = (),
          general: list[dict] = ()) -> dict:
    """Check facts against the rules of `year`; answer queries, claims and general statements. Returns plain JSON-ready data."""
    p = Problem(domain, facts, year)
    out = {"year": year, "rules_in_force": len(p.rules), "facts_used": p.facts, "facts_rejected": p.rejected}
    result, solver = p.check()
    if result == z3.unsat:
        return {**out, "status": "inconsistent", "basis": p.basis(p.core(solver))}
    if result != z3.sat:
        return {**out, "status": "unknown", "reason": solver.reason_unknown()}
    model = solver.model()
    answers, checks = [], []
    for name in queries:
        answers.append(p.query(name, model) if name in domain.terms
                       else {"query": name, "status": "rejected", "reason": "unknown term"})
    for c in claims:
        checks.append(p.claim(c, model) if c.get("term") in domain.terms
                      else {"claim": str(c), "status": "rejected", "reason": "unknown term"})
    if any(x["status"] == "open" for x in answers + checks):
        _second_pass(domain, p, year, queries, claims, answers, checks)
    statements = [{**p.general(g), "draft_says": g.get("draft_says")} for g in general]
    return {**out, "status": "consistent", "queries": answers, "claims": checks, "general": statements}


def _second_pass(domain, first, year, queries, claims, answers, checks):
    """Results still open are tried again with what the case does not mention set to its `absent` value (an amount
    nobody states is zero). A result settled this way lists the assumptions it rests on in `assumed_absent`. A case with
    no facts at all stays open: zeros alone would make up a case nobody described."""
    if not first.facts:
        return
    assumed = {t.name: t.absent for t in domain.terms.values()
               if t.input and t.absent is not None and t.name not in first.facts and t.name not in first.rejected}
    if not assumed:
        return
    p = Problem(domain, {**first.facts, **assumed}, year)
    result, solver = p.check()
    if result != z3.sat:
        return
    model = solver.model()
    for rows, items, run in ((answers, queries, p.query), (checks, claims, p.claim)):
        for i, item in enumerate(items):
            if rows[i]["status"] == "open":
                row = run(item, model)
                if row["status"] != "open" and "basis" in row:
                    row["assumed_absent"] = [b["fact"] for b in row["basis"] if b.get("fact") in assumed]
                    rows[i] = row


def catalogue(domain: Domain) -> str:
    """The vocabulary as text, for the model that maps a question onto terms."""
    lines = []
    for t in domain.terms.values():
        kind = t.type if t.type != "enum" else "one of " + "|".join(t.values)
        lines.append(f"- {t.name} ({kind}{'' if t.input else ', derived'}): {t.desc}")
    return "\n".join(lines)
