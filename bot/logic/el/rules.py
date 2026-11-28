"""Rules of Swiss supplementary benefits law (EL) as Z3 constraints over bot/logic/el/terms.py.

Sources: ELG SR 831.30, ELV SR 831.301, ATSG SR 830.1 as in force in the year asked; WEL as of 1 January 2025 where they are silent.
Pattern: each rule defines one derived term. An exception sits inside the rule as an If on the exception's own fact, so a
fact that does not matter for the branch taken need not be stated, and a fact that does matter leaves the term open.
"""
from datetime import date, timedelta
from fractions import Fraction

import z3

from bot.logic.engine import Derivation, Rule, maximum, minimum, round_up

from . import figures as F


def q(value) -> z3.ExprRef:
    """An exact rational constant."""
    return z3.RealVal(str(Fraction(str(value))))


def scaled(expr, k, n, top=8):
    """expr * k / n for integer terms k and n, without multiplying variables: a chain over the small values they can take."""
    out = expr
    for total in range(top, 0, -1):
        for part in range(total, 0, -1):
            out = z3.If(z3.And(k == part, n == total), expr * q(Fraction(part, total)), out)
    return out


def years_of(table, year):
    return table[year] if isinstance(table, dict) else table


# ---------------------------------------------------------------- living needs
def child_series_11_plus(amount, n):
    """Total for n children aged 11+: first two full, next two 2/3, others 1/3 (Art. 10 Abs. 1 Bst. a Ziff. 3 ELG)."""
    full, two_thirds, third = q(amount), q(Fraction(amount) * 2 / 3), q(Fraction(amount) / 3)
    return z3.If(n <= 2, z3.ToReal(n) * full,
                 z3.If(n <= 4, 2 * full + z3.ToReal(n - 2) * two_thirds,
                       2 * full + 2 * two_thirds + z3.ToReal(n - 4) * third))


def child_series_under_11(amount, n):
    """Total of the amounts for ranks 1..n at the under-11 rate: each rank 5/6 of the previous; the fifth amount also for later ones (Ziff. 4)."""
    values, a = [], Fraction(amount)
    for _ in range(5):
        values.append(a)
        a = a * 5 / 6
    totals = [sum(values[:i]) for i in range(6)]
    out = q(totals[5]) + z3.ToReal(n - 5) * q(values[4])
    for i in range(4, -1, -1):
        out = z3.If(n == i, q(totals[i]), out)
    return out


def r_living(V, y):
    adult = z3.If(V.is_("unit", "couple"), q(F.LIVING_COUPLE[y]), q(F.LIVING_SINGLE[y]))
    # Children are ranked by age over both groups (Rz 3224.04 WEL, examples in Anhang 10.1): children aged 11+ come first,
    # so a child under 11 takes the position after all of them, and its group pays positions older+1 .. older+younger.
    older, younger = V["n_children_11_plus"], V["n_children_under_11"]
    children = child_series_11_plus(F.LIVING_CHILD_11_PLUS[y], older) + \
        child_series_under_11(F.LIVING_CHILD_UNDER_11[y], older + younger) - \
        child_series_under_11(F.LIVING_CHILD_UNDER_11[y], older)
    return [z3.Implies(V.is_("lives_in", "home"), V["living_needs"] == adult + children),
            z3.Implies(V.is_("lives_in", "heim"), V["living_needs"] == 0)]


# ---------------------------------------------------------------- housing
def r_housing_gross(V, y):
    rented = V["housing_cost_base"] + z3.If(V["self_heating"], q(F.HEATING_FLAT[y]), q(0))
    own = V["housing_cost_base"] + q(F.ANCILLARY_FLAT[y])
    return [z3.Implies(V.is_("housing", "rented"), V["housing_cost_gross"] == rented),
            z3.Implies(z3.Or(V.is_("housing", "owned"), V.is_("housing", "usufruct_or_housing_right")), V["housing_cost_gross"] == own),
            z3.Implies(V.is_("housing", "none"), V["housing_cost_gross"] == 0)]


def r_rent_ceiling(V, y):
    k, n = V["persons_in_calc"], V["persons_in_household"]

    def of_region(region):
        first, second, third, fourth = F.RENT_CEILING[y][region]
        return z3.If(k <= 1,
                     z3.If(n <= 1, q(first), q(Fraction(first + second, 2))),   # alone; flat-share: two-person ceiling halved
                     z3.If(k == 2, q(first + second),
                           z3.If(k == 3, q(first + second + third), q(first + second + third + fourth))))

    base = z3.If(V.is_("rent_region", "region_1"), of_region("region_1"),
                 z3.If(V.is_("rent_region", "region_2"), of_region("region_2"), of_region("region_3")))
    adjusted = base
    for pct in range(-10, 11):
        adjusted = z3.If(V["rent_ceiling_adjust_pct"] == pct, base * q(Fraction(100 + pct, 100)), adjusted)
    wheel = z3.If(V["wheelchair_needed"], scaled(q(F.WHEELCHAIR_SUPPLEMENT[y]), k, n), q(0))
    return [z3.Implies(V.is_("lives_in", "home"), V["rent_ceiling"] == adjusted + wheel)]


def r_rent(V, y):
    share = scaled(V["housing_cost_gross"], V["persons_in_calc"], V["persons_in_household"])
    return [z3.Implies(V.is_("lives_in", "home"), V["rent_recognised"] == minimum(share, V["rent_ceiling"])),
            z3.Implies(V.is_("lives_in", "heim"), V["rent_recognised"] == 0)]


# ---------------------------------------------------------------- premiums
def r_premium_person(i):
    def build(V, y):
        return z3.Implies(V["persons_in_calc"] >= i, V[f"premium_recognised_{i}"] == minimum(V[f"premium_actual_{i}"], V[f"premium_average_{i}"]))
    return build


def _sum_people(V, stem):
    k = V["persons_in_calc"]
    return V[f"{stem}_1"] + z3.If(k >= 2, V[f"{stem}_2"], q(0)) + z3.If(k >= 3, V[f"{stem}_3"], q(0)) + \
        z3.If(k >= 4, V["premium_further_persons"], q(0))


# ---------------------------------------------------------------- minimum income
def r_minimum_income(V, y):
    L = F.LIVING_SINGLE[y]
    d = V["iv_degree"]
    invalid = z3.If(z3.Or(V["age"] >= 60, V["iv_min_income_exempt"]), q(0),
                    z3.If(d < 40, q(0), z3.If(d < 50, q(Fraction(L) * 4 / 3), z3.If(d < 60, q(L), z3.If(d < 70, q(Fraction(L) * 2 / 3), q(0))))))
    a = V["age"]
    widow = z3.If(V["widow_has_minor_children"], q(0),
                  z3.If(a < 40, q(2 * L), z3.If(a < 50, q(L), z3.If(a < 60, q(Fraction(L) * 2 / 3), q(0)))))
    return [z3.Implies(V.is_("beneficiary_type", "invalid"), V["minimum_income"] == invalid),
            z3.Implies(V.is_("beneficiary_type", "widow"), V["minimum_income"] == widow),
            z3.Implies(z3.Or(V.is_("beneficiary_type", "old_age"), V.is_("beneficiary_type", "other")), V["minimum_income"] == 0)]


def r_earned_allowance(V, y):
    no_children = z3.And(V["n_children_11_plus"] == 0, V["n_children_under_11"] == 0)
    return V["earned_allowance"] == z3.If(z3.And(V.is_("unit", "single"), no_children),
                                          q(F.EARNED_ALLOWANCE_SINGLE[y]), q(F.EARNED_ALLOWANCE_FAMILY[y]))


def r_earned_base(V, y):
    return V["earned_base"] == maximum(maximum(V["earned_income_claimant"], V["minimum_income"]) + V["earned_income_children"]
                                       - V["earned_allowance"], q(0))


# ---------------------------------------------------------------- assets
def r_asset_allowance(V, y):
    adult = z3.If(V.is_("unit", "single"), q(F.ASSET_ALLOWANCE_SINGLE), q(F.ASSET_ALLOWANCE_COUPLE))
    children = z3.ToReal(V["n_children_11_plus"] + V["n_children_under_11"]) * q(F.ASSET_ALLOWANCE_CHILD)
    return V["asset_allowance"] == adult + children


def r_property_allowance(V, y):
    return V["property_allowance"] == z3.If(V["property_self_occupied"],
                                            z3.If(V["property_high_allowance"], q(F.PROPERTY_ALLOWANCE_HIGH), q(F.PROPERTY_ALLOWANCE)),
                                            q(0))


def r_property_net(V, y):
    value, mortgage = V["property_value"], V["mortgage_debt"]
    after_allowance = maximum(value - V["property_allowance"], q(0))
    self_occupied = after_allowance - minimum(mortgage, after_allowance)
    other = value - minimum(mortgage, value)
    return V["property_net_counted"] == z3.If(value == 0, q(0), z3.If(V["property_self_occupied"], self_occupied, other))


def r_net_assets(V, y):
    gross = V["assets_adults"] + V["assets_children"] + V["waived_assets_current"] - V["debts_other"] + V["property_net_counted"]
    return V["net_assets_counted"] == maximum(gross - V["asset_allowance"], q(0))


def r_net_share(V, y):
    net = V["net_assets_counted"]
    has_home = z3.And(V["property_self_occupied"], V["property_value"] > 0)
    split = z3.If(has_home, z3.If(V.is_("lives_in", "heim"), net * q("3/4"), net * q("1/4")), net * q("1/2"))
    return V["net_assets_share"] == z3.If(V.is_("unit", "couple_split"), split, net)


def r_drawdown(V, y):
    share = V["net_assets_share"]
    statutory = z3.If(V.is_("beneficiary_type", "old_age"), share * q("1/10"), share * q("1/15"))
    out = statutory
    for name, rate in (("one_fifth", "1/5"), ("one_sixth", "1/6"), ("one_seventh", "1/7"), ("one_eighth", "1/8"), ("one_ninth", "1/9")):
        out = z3.If(z3.And(V.is_("lives_in", "heim"), V.is_("heim_drawdown", name)), share * q(rate), out)
    return V["drawdown"] == out


def r_threshold_assets(V, y):
    value, mortgage = V["property_value"], V["mortgage_debt"]
    other_property = z3.If(z3.Or(value == 0, V["property_self_occupied"]), q(0), value - minimum(mortgage, value))
    return V["threshold_assets"] == V["assets_adults"] + V["waived_assets_current"] - V["debts_other"] + other_property


def r_asset_threshold(V, y):
    return V["asset_threshold"] == z3.If(V.is_("unit", "single"), q(F.THRESHOLD_SINGLE), q(F.THRESHOLD_COUPLE))


# ---------------------------------------------------------------- result
def r_expenses(V, y):
    personal = z3.If(V.is_("lives_in", "heim"), V["heim_personal_expenses"], q(0))
    return V["recognised_expenses"] == V["living_needs"] + V["rent_recognised"] + V["heim_tax_recognised"] + personal + V["premium_recognised"] + \
        V["childcare_recognised"] + V["property_costs"] + V["other_recognised_expenses"]


def r_income(V, y):
    return V["counted_income"] == V["earned_two_thirds"] + V["earned_spouse_counted"] + V["earned_income_iv_daily"] + V["pensions_income"] + \
        V["annuity_counted"] + V["other_income_full"] + V["rental_income"] + V["helplessness_counted"] + V["drawdown"]


def r_annual_el(V, y):
    surplus = V["expense_surplus"]
    floor = minimum(maximum(V["highest_premium_reduction"], V["premium_recognised"] * q("3/5")), V["premium_actual_total"])
    return [z3.Implies(surplus <= 0, V["annual_el"] == 0),
            z3.Implies(surplus > 0, V["annual_el"] == maximum(surplus, floor))]


# ---------------------------------------------------------------- personal conditions
def r_karenz(V, y):
    five = z3.Or(V.is_("entitlement_basis", "iv_pension"), V.is_("entitlement_basis", "would_have_iv"), V.is_("entitlement_basis", "survivor"),
                 V.is_("entitlement_basis", "would_have_survivor"), V.is_("entitlement_basis", "orphan"))
    old_age = z3.Or(V.is_("entitlement_basis", "old_age"), V.is_("entitlement_basis", "would_have_old_age"))
    treaty = z3.If(five, z3.IntVal(5), z3.If(z3.And(old_age, V["old_age_replaces_iv_or_survivor"]), z3.IntVal(5), z3.IntVal(10)))
    return V["karenz_required_years"] == z3.If(z3.Or(V.is_("nationality_group", "swiss"), V.is_("nationality_group", "eu_efta")), z3.IntVal(0),
                                               z3.If(V.is_("nationality_group", "refugee_stateless"), z3.IntVal(5),
                                                     z3.If(V.is_("nationality_group", "treaty_state"), treaty, z3.IntVal(10))))


def r_karenz_met(V, y):
    return V["karenz_met"] == z3.Or(V["karenz_required_years"] == 0, V["years_in_switzerland"] >= z3.ToReal(V["karenz_required_years"]))


def r_personal(V, y):
    b = "entitlement_basis"
    # Art. 5 Abs. 4 ELG allows other foreigners only Art. 4 Abs. 1 Bst. a, abis, ater, b Ziff. 2, c and Art. 4 Abs. 2.
    other_foreign_excluded = z3.Or(V.is_(b, "would_have_old_age"), V.is_(b, "would_have_iv"), V.is_(b, "orphan"))
    basis_ok = z3.And(z3.Not(V.is_(b, "none")), z3.Not(z3.And(V.is_("nationality_group", "other_foreign"), other_foreign_excluded)))
    minor_he = z3.And(V.is_(b, "iv_helplessness"), V["age"] < 18)
    return V["personal_conditions_met"] == z3.And(V["resides_in_switzerland"], basis_ok, V["karenz_met"], z3.Not(minor_he))


# ---------------------------------------------------------------- dates
def r_start(V, y):
    app = V["application_month_start"]
    heim = z3.If(V["heim_entry_within_6m"], V["heim_entry_month_start"], app)
    pension = z3.If(V["pension_decision_within_6m"], maximum(V["pension_application_month_start"], V["pension_entitlement_start"]), app)
    return V["el_start_date"] == minimum(heim, pension)


def r_change(V, y):
    reported = maximum(V["report_month_start"], V["change_month_start"])
    e = V["change_effective_date"]
    return [z3.Implies(V.is_("change_kind", "persons"), e == V["change_next_month_start"]),
            z3.Implies(V.is_("change_kind", "pension"), e == V["change_date"]),
            z3.Implies(V.is_("change_kind", "excess_up"), e == reported),
            z3.Implies(V.is_("change_kind", "excess_down"), e <= V["decision_next_month_start"]),
            z3.Implies(V.is_("change_kind", "periodic_review"), e == minimum(reported, V["decision_next_month_start"]))]


def r_abroad_suspension(V, y):
    stop = V["abroad_stop_day90_month"] if y < 2023 else V["abroad_stop_day91_month"]
    s = z3.And(V["el_suspended_abroad"], z3.Not(V["abroad_important_reason"]))
    return z3.Implies(s, V["el_suspension_date"] == stop)


# ---------------------------------------------------------------- waiver
def r_disposal_waiver(V, y):
    value, back = V["disposal_value"], V["disposal_consideration"]
    return V["disposal_waiver_amount"] == z3.If(z3.Or(V["disposal_legal_obligation"], back >= value * q("9/10")), q(0), value - back)


def r_excess_limit(V, y):
    start = V["assets_start_of_year"]
    return V["excess_use_limit"] == z3.If(start <= q(100000), q(F.EXCESS_USE_FLOOR), start * q("1/10"))


def r_waiver_type(V, y):
    e, t = "waiver_event", "waiver_type"
    return [z3.Implies(V.is_(e, "none"), V.is_(t, "none")),
            z3.Implies(V.is_(e, "disposal"), z3.If(V["disposal_waiver_amount"] > 0, V.is_(t, "asset"), V.is_(t, "none"))),
            z3.Implies(V.is_(e, "excessive_use"), z3.If(V["excess_use_amount"] > 0, V.is_(t, "asset"), V.is_(t, "none")))]


# ---------------------------------------------------------------- illness
def r_illness_ceiling(V, y):
    he = "he_degree"
    base = z3.If(V["full_orphan"], q(F.ILLNESS_FULL_ORPHAN), z3.If(V.is_("unit", "couple"), q(F.ILLNESS_HOME_COUPLE), q(F.ILLNESS_HOME_SINGLE)))
    home = z3.If(V.is_(he, "severe"), q(F.ILLNESS_HE_SEVERE), z3.If(V.is_(he, "medium"), q(F.ILLNESS_HE_MEDIUM), base))
    for name, amount in F.ILLNESS_HE_COUPLE.items():
        home = z3.If(V.is_(he, name), q(amount), home)
    return [z3.Implies(V.is_("lives_in", "home"), V["illness_cost_ceiling"] == home),
            z3.Implies(V.is_("lives_in", "heim"), V["illness_cost_ceiling"] == q(F.ILLNESS_HEIM))]


def r_illness_reimbursed(V, y):
    net, ceiling, paid = V["illness_reimbursable"], V["illness_cost_ceiling"], V["illness_reimbursed"]
    return [paid <= net, paid >= minimum(net, ceiling)]


# ---------------------------------------------------------------- the rule list
def _param_rule(name, entry):
    value, source = entry

    def build(V, y):
        return z3.Implies(V.is_("legal_parameter", name), V["legal_parameter_value"] == q(years_of(value, y)))
    return Rule(f"param.{name}", source, f"The legal figure {name} has its statutory value for the year.", build, ["legal_parameter_value"])


def _item_rule(name, entry):
    value, source, text, first_year = entry

    def build(V, y):
        if first_year and y < first_year:
            return None
        return z3.Implies(V.is_("legal_item", name), V["legal_item_value"] == q(value))
    return Rule(f"item.{name}", source, text, build, ["legal_item_value"])


def R(rule_id, source, text, build, defines):
    return Rule(rule_id, source, text, build, defines)


RULES = [
    # expenses
    R("living_needs", "Art. 10 Abs. 1 Bst. a ELG; Art. 5 ELV; Rz 3224.04 WEL", "Living needs at home are the amount for a single person or couple plus the children, each child's amount set by its rank among all children in the calculation, oldest first; a separately calculated spouse at home has the single amount, a person in a home none.", r_living, ["living_needs"]),
    R("housing_gross", "Art. 10 Abs. 1 Bst. b und c ELG; Art. 16a und 16b ELV", "Housing cost is the gross rent with any heating flat, or the rental value plus the ancillary flat.", r_housing_gross, ["housing_cost_gross"]),
    R("rent_ceiling", "Art. 10 Abs. 1 Bst. b, Abs. 1bis, 1ter und 1sexies ELG; Art. 5 Abs. 2 und 16cbis ELV; Rz 3232.08, 3232.09 und 3234.03 WEL", "The ceiling follows region and persons in the calculation; a single person sharing a dwelling has half the two-person ceiling, and the wheelchair supplement is shared by all in the household.", r_rent_ceiling, ["rent_ceiling"]),
    R("rent_recognised", "Art. 10 Abs. 1 Bst. b ELG; Art. 16c ELV", "Housing cost is split equally among all in the household and the share of those in the calculation counts up to the ceiling; nothing in a home.", r_rent, ["rent_recognised"]),
    R("premium_1", "Art. 10 Abs. 3 Bst. d ELG", "The premium of a person counts at the actual premium, at most the cantonal average.", r_premium_person(1), ["premium_recognised_1"]),
    R("premium_2", "Art. 10 Abs. 3 Bst. d ELG", "The premium of person 2 counts at the actual premium, at most the cantonal average.", r_premium_person(2), ["premium_recognised_2"]),
    R("premium_3", "Art. 10 Abs. 3 Bst. d ELG", "The premium of person 3 counts at the actual premium, at most the cantonal average.", r_premium_person(3), ["premium_recognised_3"]),
    R("premium_total", "Art. 10 Abs. 3 Bst. d ELG", "The premium amount is the sum over the persons in the calculation.", lambda V, y: V["premium_recognised"] == _sum_people(V, "premium_recognised"), ["premium_recognised"]),
    R("premium_actual_total", "Art. 16d ELV", "Actual premiums are summed over the persons in the calculation.", lambda V, y: V["premium_actual_total"] == _sum_people(V, "premium_actual"), ["premium_actual_total"]),
    R("childcare_net", "Art. 10 Abs. 3 Bst. f ELG; Rz 3292.01 WEL", "Net childcare costs are the fees less the subsidies.", lambda V, y: V["childcare_net"] == V["childcare_fees_excl_meals"] - V["childcare_subsidies"], ["childcare_net"]),
    R("childcare_qualifies", "Art. 10 Abs. 3 Bst. f ELG; Art. 16e ELV", "Childcare counts for a child under 11, with a recognised provider, and if the parents work or cannot care for health reasons.", lambda V, y: V["childcare_qualifies"] == z3.And(V["childcare_child_under_11"], V["childcare_recognised_provider"], V["childcare_parent_condition"]), ["childcare_qualifies"]),
    R("childcare_recognised", "Art. 10 Abs. 3 Bst. f ELG", "Net childcare costs are recognised only if the conditions are met.", lambda V, y: V["childcare_recognised"] == z3.If(V["childcare_qualifies"], V["childcare_net"], q(0)), ["childcare_recognised"]),
    R("property_costs", "Art. 10 Abs. 3 Bst. b ELG; Art. 16 ELV", "Mortgage interest and flat maintenance count up to the gross yield of the property.", lambda V, y: V["property_costs"] == minimum(V["mortgage_interest"] + V["maintenance_costs"], V["property_gross_yield"]), ["property_costs"]),
    R("heim_tax", "Art. 10 Abs. 2 Bst. a ELG; Anhang 13 WEL", "In a home the daily tax, up to the cantonal cap, counts for 365 days.", lambda V, y: [z3.Implies(V.is_("lives_in", "heim"), V["heim_tax_recognised"] == minimum(V["heim_daily_tax"], V["heim_daily_cap"]) * 365), z3.Implies(V.is_("lives_in", "home"), V["heim_tax_recognised"] == 0)], ["heim_tax_recognised"]),
    R("recognised_expenses", "Art. 10 ELG", "Recognised expenses are the sum of the recognised items.", r_expenses, ["recognised_expenses"]),
    # income
    R("minimum_income", "Art. 14a Abs. 2 und 3 und Art. 14b ELV; Art. 9 Abs. 5 Bst. c ELG", "A partly invalid person under 60 and a widow without minor children are counted a minimum income tied to the living needs of a single person.", r_minimum_income, ["minimum_income"]),
    R("earned_allowance", "Art. 11 Abs. 1 Bst. a ELG; Art. 4 Abs. 2 ELV", "The allowance on earned income is the single amount for a single person without children, otherwise the family amount.", r_earned_allowance, ["earned_allowance"]),
    R("earned_base", "Art. 11 Abs. 1 Bst. a ELG; Art. 14a Abs. 1 und Art. 11a ELV", "The base is the higher of earned and minimum income, plus earnings of children, less the allowance.", r_earned_base, ["earned_base"]),
    R("earned_two_thirds", "Art. 11 Abs. 1 Bst. a ELG", "Earned income counts at two thirds of the base; no rounding is prescribed.", lambda V, y: V["earned_two_thirds"] == V["earned_base"] * q("2/3"), ["earned_two_thirds"]),
    R("earned_spouse", "Art. 11 Abs. 1 Bst. a ELG", "Earned income of a spouse without EL counts at 80 percent, with no allowance.", lambda V, y: V["earned_spouse_counted"] == V["earned_income_spouse_no_el"] * q("4/5"), ["earned_spouse_counted"]),
    R("rental_income", "Art. 11 Abs. 1 Bst. b ELG; Art. 4 Abs. 4 Bst. c ELV", "The rental value of owned housing or housing under usufruct or housing right counts in full as income.", lambda V, y: V["rental_income"] == z3.If(z3.Or(V.is_("housing", "owned"), V.is_("housing", "usufruct_or_housing_right")), V["housing_cost_base"], q(0)), ["rental_income"]),
    R("annuity", "Art. 15c Abs. 3 Bst. a ELV", "Payments of an annuity with refund count at 80 percent.", lambda V, y: V["annuity_counted"] == V["annuity_payments"] * q("4/5"), ["annuity_counted"]),
    R("helplessness", "Art. 11 Abs. 3 Bst. d und Abs. 4 ELG; Art. 15b ELV", "A helplessness allowance does not count, except in a home whose daily tax includes the care.", lambda V, y: [z3.Implies(V.is_("lives_in", "home"), V["helplessness_counted"] == 0), z3.Implies(V.is_("lives_in", "heim"), V["helplessness_counted"] == z3.If(V["heim_tax_includes_care"], V["helplessness_allowance"], q(0)))], ["helplessness_counted"]),
    R("counted_income", "Art. 11 Abs. 1 ELG", "Counted income is the sum of the counted items.", r_income, ["counted_income"]),
    # assets
    R("asset_allowance", "Art. 11 Abs. 1 Bst. c ELG; Art. 4 Abs. 2 ELV", "The allowance is the amount for a single person or couple plus one for each child.", r_asset_allowance, ["asset_allowance"]),
    R("property_allowance", "Art. 11 Abs. 1 Bst. c und Abs. 1bis ELG", "A self-occupied property has an allowance of 112 500 francs, or 300 000 in the two cases of Abs. 1bis.", r_property_allowance, ["property_allowance"]),
    R("property_net", "Art. 17 Abs. 2 und 3 und Art. 17a Abs. 4 ELV", "From a self-occupied property first the allowance then the mortgage are deducted, the mortgage at most to what remains; the excess reduces no other assets.", r_property_net, ["property_net_counted"]),
    R("net_assets", "Art. 11 Abs. 1 Bst. c ELG; Art. 17 Abs. 1 ELV", "Counted assets are gross assets, waived assets and net property less debts and the allowance, at least zero.", r_net_assets, ["net_assets_counted"]),
    R("net_share", "Art. 9 Abs. 3 Bst. c ELG", "For a couple calculated separately assets are split in half, or three quarters to the spouse in the home if the other spouse lives in a property of the couple.", r_net_share, ["net_assets_share"]),
    R("drawdown", "Art. 11 Abs. 1 Bst. c und Abs. 2 ELG; Art. 4 Abs. 3 ELV", "The drawdown is one tenth for old-age pensioners and one fifteenth for others, or the canton's fraction for a person in a home.", r_drawdown, ["drawdown"]),
    R("threshold_assets", "Art. 9a Abs. 2 und 3 ELG; Art. 2 Abs. 1 ELV", "Net assets for the threshold include waived assets and leave out the self-occupied property and its mortgage.", r_threshold_assets, ["threshold_assets"]),
    R("asset_threshold", "Art. 9a Abs. 1 Bst. a und b ELG", "The threshold is 100 000 francs for a single person and 200 000 for a couple.", r_asset_threshold, ["asset_threshold"]),
    R("threshold_met", "Art. 9a Abs. 1 ELG", "Net assets must lie below the threshold.", lambda V, y: V["threshold_met"] == (V["threshold_assets"] < V["asset_threshold"]), ["threshold_met"]),
    R("assets_for_calculation", "Art. 23 Abs. 1 und 4 ELV", "The annual calculation uses assets on 1 January, or those at the start if lower income is made credible.", lambda V, y: V["assets_for_calculation"] == z3.If(V["lower_income_credible"], V["assets_at_start"], V["assets_jan_1"]), ["assets_for_calculation"]),
    R("threshold_test_date", "Art. 2 Abs. 2 ELV", "The threshold is tested on assets on the first day of the month from which EL is claimed.", lambda V, y: V["threshold_test_date"] == V["el_start_date"], ["threshold_test_date"]),
    # result
    R("expense_surplus", "Art. 9 Abs. 1 ELG", "The excess is recognised expenses less counted income.", lambda V, y: V["expense_surplus"] == V["recognised_expenses"] - V["counted_income"], ["expense_surplus"]),
    R("income_surplus", "Art. 14 Abs. 6 ELG", "An income surplus is the amount by which income exceeds expenses.", lambda V, y: [z3.Implies(V["expense_surplus"] < 0, V["income_surplus"] == -V["expense_surplus"]), z3.Implies(V["expense_surplus"] >= 0, V["income_surplus"] == 0)], ["income_surplus"]),
    R("reduction_bound", "Assumption, cf. Rz 3720.04 WEL", "The highest premium reduction is treated as not above the actual premium, so a large excess fixes the benefit without knowing it.", lambda V, y: V["highest_premium_reduction"] <= V["premium_actual_total"], []),
    R("annual_el", "Art. 9 Abs. 1 ELG; Rz 3720.01 und 3720.04 WEL; Art. 14 Abs. 6 ELG", "The annual EL is the excess, at least the higher of the top premium reduction and 60 percent of the premium amount, capped at the actual premium; none with an income surplus.", r_annual_el, ["annual_el"]),
    R("monthly_el", "Art. 21a ELV; Art. 19 Abs. 1 ATSG", "The monthly amount is one twelfth rounded up to the next franc.", lambda V, y: V["monthly_el"] == round_up(V["annual_el"] / 12), ["monthly_el"]),
    # entitlement
    R("karenz_required", "Art. 5 Abs. 1-3 ELG; Rz 2410.01, 2420.01-2420.03 WEL", "Swiss and EU/EFTA persons wait no years, refugees five, others ten, and treaty-state nationals five with an IV or survivor pension or an old-age pension replacing one.", r_karenz, ["karenz_required_years"]),
    R("karenz_met", "Art. 5 Abs. 1 ELG", "The waiting period is met by enough uninterrupted years immediately before the claim.", r_karenz_met, ["karenz_met"]),
    R("personal_conditions", "Art. 4, 5 Abs. 4 und 6 ELG", "Domicile and residence in Switzerland, a basis under Art. 4 ELG, the waiting period, and age 18 for a claim based on a helplessness allowance.", r_personal, ["personal_conditions_met"]),
    R("el_entitled", "Art. 2, 4-6 und 9a ELG", "Entitlement needs the personal conditions and assets below the threshold.", lambda V, y: V["el_entitled"] == z3.And(V["personal_conditions_met"], V["threshold_met"]), ["el_entitled"]),
    # start, change and end
    R("el_start", "Art. 12 Abs. 1 und 2 ELG; Art. 22 Abs. 1 ELV", "The claim starts with the application month; within 6 months of a home entry with the month of entry; within 6 months of a pension decision with the month of the pension application, at the earliest the pension entitlement.", r_start, ["el_start_date"]),
    R("change_effective", "Art. 25 Abs. 2 ELV", "A change takes effect by kind: next month for persons, pension date for pensions, month reported but not before it occurred for a higher excess, at the latest after the decision for a lower one.", r_change, ["change_effective_date"]),
    R("recalc_possible", "Art. 25 Abs. 3 ELV", "A recalculation for asset drawdown is possible only once a year.", lambda V, y: V["recalc_possible"] == z3.Not(V["recalc_done_this_year"]), ["recalc_possible"]),
    # abroad
    R("suspended_abroad", "Art. 4 Abs. 3 ELG; Art. 1 Abs. 1 und Art. 1a Abs. 1 ELV", "Without an important reason over 90 days in one stay or a calendar year suspends the EL; with one, over 365 days.", lambda V, y: V["el_suspended_abroad"] == z3.If(V["abroad_important_reason"], V["abroad_days"] > 365, V["abroad_over_limit"]), ["el_suspended_abroad"]),
    R("suspension_date", "Art. 1 Abs. 1 und 2 ELV", "Without an important reason the EL stops from the start of the month holding the 91st day abroad (90th day until 2022).", r_abroad_suspension, ["el_suspension_date"]),
    R("suspension_date_important", "Art. 1a Abs. 1 ELV", "With an important reason the EL stops at the end of the month holding the 365th day abroad.", lambda V, y: z3.Implies(z3.And(V["el_suspended_abroad"], V["abroad_important_reason"]), V["el_suspension_date"] == V["abroad_day365_next_month_start"]), ["el_suspension_date"]),
    R("resume_date", "Art. 1 Abs. 3 ELV", "Without an important reason the EL resumes from the month after return.", lambda V, y: z3.Implies(z3.And(V["el_suspended_abroad"], z3.Not(V["abroad_important_reason"])), V["el_resume_date"] == V["abroad_return_next_month_start"]), ["el_resume_date"]),
    R("resume_date_important", "Art. 1a Abs. 2 ELV", "With an important reason the EL resumes from the month of return.", lambda V, y: z3.Implies(z3.And(V["el_suspended_abroad"], V["abroad_important_reason"]), V["el_resume_date"] == V["abroad_return_month_start"]), ["el_resume_date"]),
    # waiver
    R("disposal_waiver", "Art. 11a Abs. 2 ELG; Art. 17b Bst. a und 17c ELV", "Disposal without legal duty for less than 90 percent is a waiver in the amount of the difference.", r_disposal_waiver, ["disposal_waiver_amount"]),
    R("excess_limit", "Art. 11a Abs. 3 ELG", "Allowed yearly use is 10 percent of assets, or 10 000 francs for assets up to 100 000.", r_excess_limit, ["excess_use_limit"]),
    R("excess_amount", "Art. 17d Abs. 1-3 ELV", "Excessive use is actual use less justified use less the allowed amount, at least zero.", lambda V, y: V["excess_use_amount"] == maximum(V["assets_used_in_year"] - V["assets_used_justified"] - V["excess_use_limit"], q(0)), ["excess_use_amount"]),
    R("waiver_type_assets", "Art. 11a Abs. 2 und 3 ELG; Art. 17b ELV", "A disposal or excessive use with a positive amount is an asset waiver, otherwise there is none.", r_waiver_type, ["waiver_type"]),
    R("waiver_type_decline", "Rz 3532.09 WEL", "A significant decline in assets that cannot be explained is an asset waiver.", lambda V, y: z3.Implies(V.is_("waiver_event", "unexplained_decline"), V.is_("waiver_type", "asset")), ["waiver_type"]),
    R("waiver_type_work", "Art. 11a Abs. 1 ELG", "Voluntarily not working counts as hypothetical earned income: an income waiver.", lambda V, y: z3.Implies(V.is_("waiver_event", "forgone_work"), V.is_("waiver_type", "income")), ["waiver_type"]),
    R("waiver_type_income_right", "Art. 11a Abs. 2 ELG; Rz 3491.03 WEL", "Not pursuing income due, such as maintenance, is an income waiver.", lambda V, y: z3.Implies(V.is_("waiver_event", "forgone_income_right"), V.is_("waiver_type", "income")), ["waiver_type"]),
    R("waiver_type_usufruct", "Art. 15e ELV", "Giving up a usufruct or housing right counts its yearly value as income: an income waiver.", lambda V, y: z3.Implies(V.is_("waiver_event", "gave_up_usufruct"), V.is_("waiver_type", "income")), ["waiver_type"]),
    # repayment
    R("estate_valuation", "Art. 27a Abs. 1 ELV", "The estate is valued at the date of death.", lambda V, y: V["estate_valuation_date"] == V["death_date"], ["estate_valuation_date"]),
    R("repay_heirs", "Art. 16a Abs. 1 und 2 ELG", "Heirs repay lawfully received EL from the estate above 40 000 francs; for a couple only from the estate of the second to die.", lambda V, y: V["repay_heirs_amount"] == z3.If(V["spouse_survives"], q(0), minimum(maximum(V["estate_net_value"] - F.ESTATE_EXEMPT, q(0)), V["el_received_total"])), ["repay_heirs_amount"]),
    R("repay_deadline", "Art. 27 Abs. 1 und 2 ELV", "Repayment is due in 3 months after the decision is final, or 1 year if property must be sold.", lambda V, y: V["repay_heirs_deadline_months"] == z3.If(V["repay_needs_property_sale"], z3.IntVal(12), z3.IntVal(3)), ["repay_heirs_deadline_months"]),
    R("repay_unlawful", "Art. 25 Abs. 1 ATSG", "Unlawfully received benefits are repaid unless received in good faith and repayment is a great hardship.", lambda V, y: V["repay_unlawful_due"] == z3.If(z3.And(V["good_faith"], V["great_hardship"]), q(0), V["unlawful_amount"]), ["repay_unlawful_due"]),
    # illness
    R("illness_ceiling", "Art. 14 Abs. 3-5 ELG; Art. 19b ELV", "Cantons must allow at least 25 000 francs for a single person at home, 50 000 for a couple, 10 000 for a full orphan, 6 000 in a home, more with helplessness at home.", r_illness_ceiling, ["illness_cost_ceiling"]),
    R("illness_reimbursable", "Art. 14 Abs. 6 ELG", "Costs count only above an income surplus.", lambda V, y: V["illness_reimbursable"] == maximum(V["illness_costs"] - V["income_surplus"], q(0)), ["illness_reimbursable"]),
    R("illness_reimbursed", "Art. 14 Abs. 1, 3 und 6 ELG", "Costs above the surplus are reimbursed at least up to the minimum ceiling; a canton may allow more.", r_illness_reimbursed, ["illness_reimbursed"]),
    # procedure
    R("advance_due", "Art. 21 Abs. 1 und 2 ELV; Art. 19 Abs. 4 ATSG", "After 90 days without decision advances are due if the applicant cooperated fully and the claim appears proven.", lambda V, y: V["advance_due"] == z3.And(V["processing_days"] > 90, V["cooperated_fully"], V["claim_appears_proven"]), ["advance_due"]),
    R("competence", "Art. 21 Abs. 1, 1bis, 1quater und 1quinquies ELG", "The canton of domicile is competent and stays so on entering a home elsewhere, whereas a person coming directly from abroad falls to the canton where domicile is founded.", lambda V, y: [z3.Implies(z3.Not(V["heim_in_other_canton"]), V.is_("competent_canton", "current_domicile")), z3.Implies(z3.And(V["heim_in_other_canton"], z3.Not(V["heim_entry_from_abroad"])), V.is_("competent_canton", "domicile_before_heim")), z3.Implies(z3.And(V["heim_in_other_canton"], V["heim_entry_from_abroad"]), V.is_("competent_canton", "domicile_founded"))], ["competent_canton"]),
]
# The engine reads a date term of the model through date.fromordinal, which raises on values below 1: keep dates in its range.
DATE_TERMS = ["application_date", "heim_entry_date", "pension_application_date", "pension_entitlement_start", "pension_decision_date", "change_date", "report_date",
              "decision_date", "condition_lapsed_date", "abroad_departure_date", "abroad_return_date", "death_date", "heirs_knowledge_date", "payment_date", "knowledge_date",
              "application_month_start", "heim_entry_month_start", "pension_application_month_start", "el_start_date", "change_month_start", "change_next_month_start",
              "report_month_start", "decision_next_month_start", "change_effective_date", "el_end_date", "el_reclaim_from_date", "recalc_next_date", "abroad_stop_day90_month",
              "abroad_stop_day91_month", "abroad_return_month_start", "abroad_return_next_month_start", "abroad_day365_next_month_start", "el_suspension_date", "el_resume_date",
              "threshold_test_date", "estate_valuation_date", "repay_heirs_lapse_date", "repay_unlawful_lapse_date"]
RULES.append(R("calendar_range", "technical, not law", "Dates lie in the range of the Python calendar.", lambda V, y: [z3.And(V[t] >= 1, V[t] <= 3652059) for t in DATE_TERMS], []))
RULES += [_param_rule(n, e) for n, e in F.PARAMETERS.items()]
RULES += [_item_rule(n, e) for n, e in F.ITEMS.items()]


# ---------------------------------------------------------------- calendar helpers
def d(value) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def month_start(value) -> date:
    return d(value).replace(day=1)


def next_month_start(value) -> date:
    x = d(value)
    return date(x.year + 1, 1, 1) if x.month == 12 else date(x.year, x.month + 1, 1)


def month_end(value) -> date:
    return next_month_start(value) - timedelta(days=1)


def add_months(value, months: int) -> date:
    x = d(value)
    m = x.month - 1 + months
    y, m = x.year + m // 12, m % 12 + 1
    last = (date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)) - timedelta(days=1)
    return date(y, m, min(x.day, last.day))


def abroad_scan(departure, back, prior: int):
    """(over the limit, month start holding day 90, month start holding day 91). Days of departure and return are not abroad.

    Counts both the one stay and the calendar year; a new departure in a year with already 90 days stops at the month of departure.
    """
    dep, ret = d(departure), d(back)
    if prior >= 90:
        return True, month_start(dep), month_start(dep)
    stay, year_days, year, day90, day91 = 0, prior, dep.year, None, None
    cur = dep + timedelta(days=1)
    while cur < ret:
        if cur.year != year:
            year, year_days = cur.year, 0
        stay, year_days = stay + 1, year_days + 1
        if max(stay, year_days) == 90 and day90 is None:
            day90 = month_start(cur)
        if max(stay, year_days) == 91 and day91 is None:
            day91 = month_start(cur)
            break
        cur += timedelta(days=1)
    return day91 is not None, day90, day91


def reduced_waivers(a1, y1, a2, y2, calc_year):
    """Waived assets on 1 January of calc_year: one reduction of 10 000 per year in total, over all waivers (Art. 17e ELV; Rz 3531.03 WEL).

    A waiver is carried unchanged to 1 January of the following year and can only be reduced from the January after that.
    """
    total = Fraction(0)
    waivers = sorted([(int(y1), Fraction(str(a1))), (int(y2), Fraction(str(a2)))], key=lambda w: w[0])
    first_year = waivers[0][0]
    for jan in range(first_year + 1, int(calc_year) + 1):
        total += sum((a for yr, a in waivers if yr == jan - 1), Fraction(0))
        reducible = total - sum((a for yr, a in waivers if yr == jan - 1), Fraction(0))
        total -= min(Fraction(F.WAIVER_ANNUAL_REDUCTION), max(reducible, Fraction(0)))
    return total


def _important_days(departure, back):
    return (d(back) - d(departure)).days - 1


D = Derivation
DERIVATIONS = [
    D("application_month_start", ["application_date"], month_start, "Art. 12 Abs. 1 ELG"),
    D("heim_entry_month_start", ["heim_entry_date"], month_start, "Art. 12 Abs. 2 ELG"),
    D("pension_application_month_start", ["pension_application_date"], month_start, "Art. 22 Abs. 1 ELV"),
    D("heim_entry_within_6m", ["application_date", "heim_entry_date"], lambda a, h: d(a) <= add_months(h, 6), "Art. 12 Abs. 2 ELG"),
    D("pension_decision_within_6m", ["application_date", "pension_decision_date"], lambda a, p: d(a) <= add_months(p, 6), "Art. 22 Abs. 1 ELV"),
    D("change_month_start", ["change_date"], month_start, "Art. 25 Abs. 2 ELV"),
    D("change_next_month_start", ["change_date"], next_month_start, "Art. 25 Abs. 2 Bst. a ELV"),
    D("report_month_start", ["report_date"], month_start, "Art. 25 Abs. 2 Bst. b ELV"),
    D("decision_next_month_start", ["decision_date"], next_month_start, "Art. 25 Abs. 2 Bst. c ELV"),
    D("el_end_date", ["condition_lapsed_date"], month_end, "Art. 12 Abs. 3 ELG"),
    D("el_reclaim_from_date", ["condition_lapsed_date"], next_month_start, "Art. 12 Abs. 3 ELG; Art. 25 Abs. 1 ATSG"),
    D("recalc_next_date", ["last_recalc_year"], lambda y: date(int(y) + 1, 1, 1), "Art. 25 Abs. 3 ELV"),
    D("abroad_days", ["abroad_departure_date", "abroad_return_date"], _important_days, "Art. 1 Abs. 4 und Art. 1a Abs. 3 ELV"),
    D("abroad_over_limit", ["abroad_departure_date", "abroad_return_date", "abroad_prior_days_in_year"], lambda a, b, p: abroad_scan(a, b, int(p))[0], "Art. 1 Abs. 1 und 2 ELV"),
    D("abroad_stop_day90_month", ["abroad_departure_date", "abroad_return_date", "abroad_prior_days_in_year"], lambda a, b, p: abroad_scan(a, b, int(p))[1], "Art. 1 Abs. 1 ELV (until 2022)"),
    D("abroad_stop_day91_month", ["abroad_departure_date", "abroad_return_date", "abroad_prior_days_in_year"], lambda a, b, p: abroad_scan(a, b, int(p))[2], "Art. 1 Abs. 1 ELV (from 2023)"),
    D("abroad_return_month_start", ["abroad_return_date"], month_start, "Art. 1a Abs. 2 ELV"),
    D("abroad_return_next_month_start", ["abroad_return_date"], next_month_start, "Art. 1 Abs. 3 ELV"),
    D("abroad_day365_next_month_start", ["abroad_departure_date"], lambda a: next_month_start(d(a) + timedelta(days=365)), "Art. 1a Abs. 1 ELV"),
    D("waived_assets_current", ["waiver1_amount", "waiver1_year", "waiver2_amount", "waiver2_year", "calc_year"], reduced_waivers, "Art. 17e ELV; Rz 3531.02-3531.03 WEL"),
    D("maintenance_costs", ["maintenance_rate_pct", "property_gross_yield"], lambda r, g: Fraction(str(g)) * int(r) / 100, "Art. 16 ELV"),
    D("repay_heirs_lapse_date", ["heirs_knowledge_date", "payment_date"], lambda k, p: min(add_months(k, 12), add_months(p, 120)), "Art. 16b ELG"),
    D("repay_unlawful_lapse_date", ["knowledge_date", "payment_date", "criminal_longer_limit"],
      lambda k, p, c: None if c else min(add_months(k, 36), add_months(p, 60)), "Art. 25 Abs. 2 ATSG"),
]
