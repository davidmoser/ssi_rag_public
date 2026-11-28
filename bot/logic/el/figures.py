"""Amounts of Swiss supplementary benefits law (EL) by year 2021-2025, each with the article it comes from.

Checked by hand against the Fedlex versions in text/fedlex (ELG SR 831.30 and ELV SR 831.301, German, in force 1 January of each year).
2022 repeats 2021 and 2024 repeats 2023: the amounts move with the pension adjustments (2021, 2023, 2025).
"""

YEARS = (2021, 2022, 2023, 2024, 2025)
REGIONS = ("region_1", "region_2", "region_3")


def _by_year(a, b, c):
    """a for 2021-2022, b for 2023-2024, c for 2025."""
    return {2021: a, 2022: a, 2023: b, 2024: b, 2025: c}


# General living needs per year. Art. 10 Abs. 1 Bst. a ELG.
LIVING_SINGLE = _by_year(19610, 20100, 20670)           # Ziff. 1
LIVING_COUPLE = _by_year(29415, 30150, 31005)           # Ziff. 2
LIVING_CHILD_11_PLUS = _by_year(10260, 10515, 10815)    # Ziff. 3: first two children full, next two 2/3, others 1/3
LIVING_CHILD_UNDER_11 = _by_year(7200, 7380, 7590)      # Ziff. 4: each further child 5/6 of the previous, fifth also for later ones

# Rent ceilings per year: first person, second, third, fourth person. Art. 10 Abs. 1 Bst. b Ziff. 1 and 2 ELG.
RENT_CEILING = _by_year(
    {"region_1": (16440, 3000, 2160, 1920), "region_2": (15900, 3000, 1800, 1800), "region_3": (14520, 3000, 1800, 1560)},
    {"region_1": (17580, 3240, 2280, 2100), "region_2": (17040, 3180, 1920, 1980), "region_3": (15540, 3240, 1920, 1680)},
    {"region_1": (18900, 3420, 2460, 2280), "region_2": (18300, 3420, 2040, 2160), "region_3": (16680, 3480, 2040, 1800)},
)
WHEELCHAIR_SUPPLEMENT = _by_year(6000, 6420, 6900)      # Art. 10 Abs. 1 Bst. b Ziff. 3 ELG

# Flat ancillary costs of a self-occupied property (owner, usufruct, housing right). Art. 16a Abs. 3 ELV.
ANCILLARY_FLAT = _by_year(2520, 3060, 3480)
# Flat heating costs of a rented flat heated by the tenant: half the ancillary flat. Art. 16b Abs. 2 ELV.
HEATING_FLAT = {y: v // 2 for y, v in ANCILLARY_FLAT.items()}

# Allowance on earned income. Art. 11 Abs. 1 Bst. a ELG.
EARNED_ALLOWANCE_SINGLE = _by_year(1000, 1000, 1300)
EARNED_ALLOWANCE_FAMILY = _by_year(1500, 1500, 1950)

# Constant over 2021-2025.
ASSET_ALLOWANCE_SINGLE = 30000                          # Art. 11 Abs. 1 Bst. c ELG
ASSET_ALLOWANCE_COUPLE = 50000                          # Art. 11 Abs. 1 Bst. c ELG
ASSET_ALLOWANCE_CHILD = 15000                           # Art. 11 Abs. 1 Bst. c ELG
PROPERTY_ALLOWANCE = 112500                             # Art. 11 Abs. 1 Bst. c ELG
PROPERTY_ALLOWANCE_HIGH = 300000                        # Art. 11 Abs. 1bis ELG
THRESHOLD_SINGLE = 100000                               # Art. 9a Abs. 1 Bst. a ELG
THRESHOLD_COUPLE = 200000                               # Art. 9a Abs. 1 Bst. b ELG
THRESHOLD_CHILD = 50000                                 # Art. 9a Abs. 1 Bst. c ELG
WAIVER_ANNUAL_REDUCTION = 10000                         # Art. 17e Abs. 1 ELV
EXCESS_USE_FLOOR = 10000                                # Art. 11a Abs. 3 ELG
ESTATE_EXEMPT = 40000                                   # Art. 16a Abs. 1 ELG
ILLNESS_HOME_SINGLE = 25000                             # Art. 14 Abs. 3 Bst. a Ziff. 1 ELG
ILLNESS_HOME_COUPLE = 50000                             # Art. 14 Abs. 3 Bst. a Ziff. 2 ELG
ILLNESS_FULL_ORPHAN = 10000                             # Art. 14 Abs. 3 Bst. a Ziff. 3 ELG
ILLNESS_HEIM = 6000                                     # Art. 14 Abs. 3 Bst. b ELG
ILLNESS_HE_SEVERE = 90000                               # Art. 14 Abs. 4 ELG
ILLNESS_HE_MEDIUM = 60000                               # Art. 19b Abs. 1 ELV
ILLNESS_HE_COUPLE = {                                   # Art. 19b Abs. 2 ELV
    "couple_both_severe": 180000, "couple_both_medium": 120000, "couple_severe_and_medium": 150000,
    "couple_one_severe": 115000, "couple_one_medium": 85000,
}

# Fixed legal figures, reached through legal_parameter / legal_parameter_value. name: (value or {year: value}, source).
PARAMETERS = {
    "living_single": (LIVING_SINGLE, "Art. 10 Abs. 1 Bst. a Ziff. 1 ELG"),
    "living_couple": (LIVING_COUPLE, "Art. 10 Abs. 1 Bst. a Ziff. 2 ELG"),
    "living_child_11_plus": (LIVING_CHILD_11_PLUS, "Art. 10 Abs. 1 Bst. a Ziff. 3 ELG"),
    "living_child_under_11": (LIVING_CHILD_UNDER_11, "Art. 10 Abs. 1 Bst. a Ziff. 4 ELG"),
    "wheelchair_supplement": (WHEELCHAIR_SUPPLEMENT, "Art. 10 Abs. 1 Bst. b Ziff. 3 ELG"),
    "ancillary_flat": (ANCILLARY_FLAT, "Art. 16a Abs. 3 ELV"),
    "heating_flat": (HEATING_FLAT, "Art. 16b Abs. 2 ELV"),
    "earned_allowance_single": (EARNED_ALLOWANCE_SINGLE, "Art. 11 Abs. 1 Bst. a ELG"),
    "earned_allowance_family": (EARNED_ALLOWANCE_FAMILY, "Art. 11 Abs. 1 Bst. a ELG"),
    "earned_income_share": ("2/3", "Art. 11 Abs. 1 Bst. a ELG"),
    "earned_spouse_no_el_share": ("4/5", "Art. 11 Abs. 1 Bst. a ELG"),
    "earned_iv_daily_allowance_share": (1, "Art. 11 Abs. 1 Bst. a ELG"),
    "asset_allowance_single": (ASSET_ALLOWANCE_SINGLE, "Art. 11 Abs. 1 Bst. c ELG"),
    "asset_allowance_couple": (ASSET_ALLOWANCE_COUPLE, "Art. 11 Abs. 1 Bst. c ELG"),
    "asset_allowance_child": (ASSET_ALLOWANCE_CHILD, "Art. 11 Abs. 1 Bst. c ELG"),
    "property_allowance": (PROPERTY_ALLOWANCE, "Art. 11 Abs. 1 Bst. c ELG"),
    "property_allowance_high": (PROPERTY_ALLOWANCE_HIGH, "Art. 11 Abs. 1bis ELG"),
    "drawdown_general_share": ("1/15", "Art. 11 Abs. 1 Bst. c ELG"),
    "drawdown_old_age_share": ("1/10", "Art. 11 Abs. 1 Bst. c ELG"),
    "drawdown_heim_max_share": ("1/5", "Art. 11 Abs. 2 ELG"),
    "annuity_payment_share": ("4/5", "Art. 15c Abs. 3 Bst. a ELV"),
    "threshold_single": (THRESHOLD_SINGLE, "Art. 9a Abs. 1 Bst. a ELG"),
    "threshold_couple": (THRESHOLD_COUPLE, "Art. 9a Abs. 1 Bst. b ELG"),
    "threshold_child": (THRESHOLD_CHILD, "Art. 9a Abs. 1 Bst. c ELG"),
    "minimum_el_premium_share": ("3/5", "Art. 9 Abs. 1 Bst. b ELG"),
    "karenz_general_years": (10, "Art. 5 Abs. 1 ELG"),
    "karenz_refugee_years": (5, "Art. 5 Abs. 2 ELG"),
    "application_after_heim_entry_months": (6, "Art. 12 Abs. 2 ELG"),
    "application_after_pension_decision_months": (6, "Art. 22 Abs. 1 ELV"),
    "abroad_limit_days": (90, "Art. 1 Abs. 1 ELV"),
    "abroad_important_reason_limit_days": (365, "Art. 1a Abs. 1 ELV"),
    "processing_days": (90, "Art. 21 Abs. 1 ELV"),
    "drawdown_recalculations_per_year": (1, "Art. 25 Abs. 3 ELV"),
    "change_ignorable_below": (120, "Art. 25 Abs. 1 Bst. c ELV"),
    "periodic_review_years": (4, "Art. 30 ELV"),
    "waiver_annual_reduction": (WAIVER_ANNUAL_REDUCTION, "Art. 17e Abs. 1 ELV; Rz 3531.03 WEL"),
    "waiver_first_reduction_after_years": (2, "Art. 17e Abs. 2 ELV"),
    "waiver_min_consideration_share": ("9/10", "Art. 17b Bst. a ELV"),
    "excess_use_share": ("1/10", "Art. 11a Abs. 3 ELG"),
    "excess_use_floor": (EXCESS_USE_FLOOR, "Art. 11a Abs. 3 ELG"),
    "excess_use_look_back_old_age_years": (10, "Art. 11a Abs. 4 ELG"),
    "illness_claim_months": (15, "Art. 15 Bst. a ELG"),
    "illness_ceiling_heim": (ILLNESS_HEIM, "Art. 14 Abs. 3 Bst. b ELG"),
    "illness_ceiling_home_single": (ILLNESS_HOME_SINGLE, "Art. 14 Abs. 3 Bst. a Ziff. 1 ELG"),
    "illness_ceiling_home_couple": (ILLNESS_HOME_COUPLE, "Art. 14 Abs. 3 Bst. a Ziff. 2 ELG"),
    "illness_ceiling_full_orphan": (ILLNESS_FULL_ORPHAN, "Art. 14 Abs. 3 Bst. a Ziff. 3 ELG"),
    "estate_exempt": (ESTATE_EXEMPT, "Art. 16a Abs. 1 ELG"),
    "heirs_claim_knowledge_years": (1, "Art. 16b ELG"),
    "heirs_claim_absolute_years": (10, "Art. 16b ELG"),
    "heirs_repay_months": (3, "Art. 27 Abs. 1 ELV"),
    "heirs_repay_with_sale_months": (12, "Art. 27 Abs. 2 ELV"),
    "unlawful_claim_knowledge_years": (3, "Art. 25 Abs. 2 ATSG"),
    "unlawful_claim_absolute_years": (5, "Art. 25 Abs. 2 ATSG"),
    "objection_days": (30, "Art. 52 Abs. 1 ATSG"),
    "appeal_days": (30, "Art. 60 Abs. 1 ATSG"),
    "backpay_lapse_years": (5, "Art. 24 Abs. 1 ATSG"),
    "federal_share_of_annual_el": ("5/8", "Art. 13 Abs. 1 ELG"),
    "cantonal_share_of_annual_el": ("3/8", "Art. 13 Abs. 1 ELG"),
    "child_age_limit_years": (11, "Art. 10 Abs. 3 Bst. f ELG"),
    "minimum_age_helplessness_claim_years": (18, "Art. 6 ELG"),
}

# How the law treats a kind of item, reached through legal_item / legal_item_value.
# name: (share counted, or 1 yes / 0 no; source; one-sentence text; first year in force or None).
ITEMS = {
    "income_pension_ahv_iv": (1, "Art. 11 Abs. 1 Bst. d ELG", "AHV and IV pensions count in full.", None),
    "income_pension_occupational": (1, "Art. 11 Abs. 1 Bst. d ELG", "Occupational pensions count in full.", None),
    "income_pension_seized_by_debt_office": (1, "Art. 11 Abs. 1 Bst. d ELG; Art. 15d ELV e contrario",
                                             "A pension part taken by the debt enforcement office still counts: only a contribution under Art. 65d BVG reduces it.", None),
    "income_family_allowance": (1, "Art. 11 Abs. 1 Bst. f ELG", "Family, child and education allowances count in full.", None),
    "income_annuity_payment": ("4/5", "Art. 15c Abs. 3 Bst. a ELV", "A payment of a life annuity with refund counts at 80 percent.", None),
    "income_annuity_surplus": (1, "Art. 15c Abs. 3 Bst. b ELV", "The surplus share of a life annuity with refund counts in full.", None),
    "income_earned_general": ("2/3", "Art. 11 Abs. 1 Bst. a ELG", "Earned income counts at two thirds above the allowance.", None),
    "income_earned_spouse_no_el": ("4/5", "Art. 11 Abs. 1 Bst. a ELG", "Earned income of a spouse without EL counts at 80 percent.", None),
    "income_earned_with_iv_daily_allowance": (1, "Art. 11 Abs. 1 Bst. a ELG", "Earned income of an invalid person with an IV daily allowance counts in full.", None),
    "income_interest": (1, "Art. 11 Abs. 1 Bst. b ELG", "Income from assets counts in full.", None),
    "income_rent_received": (1, "Art. 11 Abs. 1 Bst. b ELG", "Rent received from a property counts in full.", None),
    "income_rental_value": (1, "Art. 11 Abs. 1 Bst. b ELG", "The rental value of the self-occupied property counts in full.", None),
    "income_maintenance_received": (1, "Art. 11 Abs. 1 Bst. h ELG", "Family maintenance received counts in full.", None),
    "income_advance_pension_as_reduced": (1, "Art. 15a ELV", "An advance old-age pension counts in its reduced amount, as a whole.", None),
    "income_advance_pension_unreduced": (0, "Art. 15a ELV", "An advance old-age pension does not count at its unreduced amount.", None),
    "income_partial_advance_whole_pension": (1, "Art. 11 Abs. 1 Bst. dbis ELG", "With a partial advance the whole pension counts.", 2024),
    "income_partial_deferral_whole_pension": (1, "Art. 11 Abs. 1 Bst. dbis ELG", "With a partial deferral the whole pension counts.", 2024),
    "income_pension_supplement_34bis": (0, "Art. 11 Abs. 3 Bst. h ELG", "The pension supplement of Art. 34bis AHVG does not count.", 2024),
    "income_helplessness_at_home": (0, "Art. 11 Abs. 3 Bst. d ELG", "A helplessness allowance does not count at home.", None),
    "income_relative_support": (0, "Art. 11 Abs. 3 Bst. a ELG", "Support from relatives does not count.", None),
    "income_social_assistance": (0, "Art. 11 Abs. 3 Bst. b ELG", "Social assistance does not count.", None),
    "income_scholarship": (0, "Art. 11 Abs. 3 Bst. e ELG", "Scholarships do not count.", None),
    "income_assistance_contribution": (0, "Art. 11 Abs. 3 Bst. f ELG", "Assistance contributions do not count.", None),
    "expense_rent": (1, "Art. 10 Abs. 1 Bst. b ELG", "Rent and ancillary costs are recognised up to the ceiling.", None),
    "expense_mortgage_interest": (1, "Art. 10 Abs. 3 Bst. b ELG", "Mortgage interest is recognised up to the gross yield.", None),
    "expense_building_maintenance_flat": (1, "Art. 10 Abs. 3 Bst. b ELG; Art. 16 ELV", "Building maintenance is recognised at the cantonal flat rate.", None),
    "expense_building_maintenance_actual": (0, "Art. 16 ELV", "Actual building maintenance costs are not recognised: the flat rate applies.", None),
    "expense_mortgage_amortisation": (0, "Art. 10 ELG", "Mortgage repayment is not among the recognised expenses, which Art. 10 ELG lists exhaustively.", None),
    "expense_car_leasing": (0, "Art. 10 ELG", "Car leasing is not among the recognised expenses.", None),
    "expense_consumer_credit_interest": (0, "Art. 10 ELG", "Interest on consumer credit is not among the recognised expenses.", None),
    "expense_maintenance_paid": (1, "Art. 10 Abs. 3 Bst. e ELG", "Family maintenance paid is recognised.", None),
    "expense_childcare_net": (1, "Art. 10 Abs. 3 Bst. f ELG", "Net childcare costs for a child under 11 are recognised.", None),
    "expense_childcare_meals": (0, "Art. 10 Abs. 3 Bst. f ELG; Rz 3292.01 WEL", "Meals are not childcare costs: living needs cover them.", None),
    "expense_social_contributions": (1, "Art. 10 Abs. 3 Bst. c ELG", "Federal social insurance contributions except health premiums are recognised.", None),
    "debt_proven_general": (1, "Art. 17 Abs. 1 ELV", "Proven debts are deducted from gross assets.", None),
    "debt_tax_loss_certificate": (1, "Art. 17 Abs. 1 ELV; Rz 3444.01 WEL", "A loss certificate proves a real debt, which neither ELV nor WEL excludes.", None),
    "counter_cash_price": (1, "Art. 17c ELV", "The price paid counts as consideration.", None),
    "counter_mortgage_taken_over": (1, "Rz 3532.06 WEL", "A mortgage taken over by the acquirer counts as consideration.", None),
    "counter_usufruct_capital": (1, "Rz 3532.07 WEL", "The capitalised value of a usufruct counts as consideration.", None),
    "counter_housing_right_capital": (1, "Rz 3532.07 WEL", "The capitalised value of a housing right counts as consideration.", None),
    "justify_building_upkeep": (1, "Art. 17d Abs. 3 Bst. b Ziff. 1 ELV", "Upkeep of own property justifies asset use.", None),
    "justify_dental": (1, "Art. 17d Abs. 3 Bst. b Ziff. 2 ELV", "Dental treatment justifies asset use.", None),
    "justify_illness_uncovered": (1, "Art. 17d Abs. 3 Bst. b Ziff. 3 ELV", "Uncovered illness costs justify asset use.", None),
    "justify_earning_costs": (1, "Art. 17d Abs. 3 Bst. b Ziff. 4 ELV", "Earning costs justify asset use.", None),
    "justify_vocational_training": (1, "Art. 17d Abs. 3 Bst. b Ziff. 5 ELV", "Vocational training justifies asset use.", None),
    "justify_living_costs_low_income": (1, "Art. 17d Abs. 3 Bst. b Ziff. 6 ELV", "Usual living costs with insufficient income justify asset use.", None),
    "justify_involuntary_loss": (1, "Art. 17d Abs. 3 Bst. c ELV", "Involuntary loss without gross negligence justifies asset use.", None),
    "justify_satisfaction_sum": (1, "Art. 17d Abs. 3 Bst. d ELV", "Use of satisfaction sums is justified.", None),
    "justify_gambling": (0, "Art. 17d Abs. 3 ELV", "Gambling is not a recognised reason.", None),
    "illness_dental": (1, "Art. 14 Abs. 1 Bst. a ELG", "Dental treatment is reimbursable.", None),
    "illness_home_care": (1, "Art. 14 Abs. 1 Bst. b ELG", "Help and care at home and in day structures are reimbursable.", None),
    "illness_temporary_heim_stay": (1, "Art. 14 Abs. 1 Bst. bbis ELG", "A stay in a home of at most 3 months is reimbursable.", None),
    "illness_prescribed_cure": (1, "Art. 14 Abs. 1 Bst. c ELG", "Prescribed cures are reimbursable.", None),
    "illness_diet": (1, "Art. 14 Abs. 1 Bst. d ELG", "Diet is reimbursable.", None),
    "illness_transport_nearest_place": (1, "Art. 14 Abs. 1 Bst. e ELG", "Transport to the nearest place of treatment is reimbursable.", None),
    "illness_aids": (1, "Art. 14 Abs. 1 Bst. f ELG", "Aids are reimbursable.", None),
    "illness_kvg_cost_sharing": (1, "Art. 14 Abs. 1 Bst. g ELG", "Cost sharing under Art. 64 KVG is reimbursable.", None),
    "valuation_self_occupied_tax_value": (1, "Art. 17a Abs. 1 ELV", "A self-occupied property counts at its cantonal tax value.", None),
    "valuation_self_occupied_market_value": (0, "Art. 17a Abs. 1 ELV", "A self-occupied property does not count at market value.", None),
    "valuation_self_occupied_insurance_value": (0, "Art. 17a Abs. 1 ELV", "A self-occupied property does not count at insurance value.", None),
    "valuation_other_property_market_value": (1, "Art. 17a Abs. 4 ELV", "Other property counts at market value.", None),
    "valuation_disposal_market_value": (1, "Art. 17a Abs. 5 ELV", "A waiver at disposal of land is tested at market value.", None),
    "valuation_disposal_tax_value": (0, "Art. 17a Abs. 5 ELV", "A waiver at disposal of land is not tested at tax value.", None),
    "valuation_estate_property_market_value": (1, "Art. 27a Abs. 2 ELV", "Land in the estate counts at market value.", None),
    "waiver_income_reduced_yearly": (0, "Art. 17e Abs. 1 ELV", "Only asset waivers are reduced yearly, income waivers are not.", None),
    "waiver_interest_on_waived_counted": (1, "Rz 3524.02 WEL", "Interest achievable on waived assets counts as income.", None),
    "waiver_gift_of_savings_is_waiver": (1, "Art. 11a Abs. 2 ELG; Art. 17b Bst. a ELV", "A gift without duty is an asset waiver.", None),
    "finance_illness_costs_by_cantons_only": (1, "Art. 16 ELG", "The cantons alone finance illness and disability costs.", None),
    "finance_illness_costs_by_federation": (0, "Art. 16 ELG", "The federation does not finance illness and disability costs.", None),
}
