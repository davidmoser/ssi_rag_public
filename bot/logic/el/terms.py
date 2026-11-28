"""Vocabulary of the EL domain (engine `Term`). Inputs are facts of a case; the others are derived by rules.

A language model maps de/fr/it questions onto these terms using only `desc`, so each one names its German legal term.
Amounts are per year in francs unless a term says otherwise. All inputs stay open until stated: state 0 or false where
a fact is absent, otherwise the result is `open` and names the missing input.

Two lookup pairs replace dozens of single-purpose terms:
- legal_parameter + legal_parameter_value: a fixed legal figure or period of the year (allowance, deadline, share).
- legal_item + legal_item_value: how the law treats a kind of item (share counted, or 1 = yes / 0 = no).
"""
from bot.logic.engine import Term

from .figures import ITEMS, PARAMETERS

_t = [
    # who and where
    Term("unit", "enum", "How the calculation is made: single person (alleinstehend, also with partner or flatmates), couple "
         "together at home (Ehepaar gemeinsam), or one spouse of a couple calculated separately because a spouse lives in a "
         "home or hospital (Ehepaar gesondert, Art. 9 Abs. 3 ELG): then run one case per spouse.",
         values=["single", "couple", "couple_split"]),
    Term("lives_in", "enum", "Where the person of this calculation lives: at home (zu Hause) or in a home or hospital for more "
         "than 3 months (Heim).", values=["home", "heim"]),
    Term("beneficiary_type", "enum", "Kind of person: old-age pensioner (Altersrentner), invalid person (Invalide), widow without "
         "own disability (nichtinvalide Witwe), or other (e.g. orphan).", values=["old_age", "invalid", "widow", "other"]),
    Term("age", "int", "Age in completed years of the claimant concerned (Alter); for minimum income the invalid person or widow."),
    Term("n_children_11_plus", "int", "Number of children in the calculation aged 11 or more: orphans with a pension or children "
         "giving rise to a child pension (rentenberechtigte Waisen, Kinder mit Kinderrente)."),
    Term("n_children_under_11", "int", "Number of children in the calculation under 11 (as above)."),
    # housing
    Term("housing", "enum", "Housing of the person at home: rented (Miete), own property (Eigentum), usufruct or housing right "
         "(Nutzniessung oder Wohnrecht), or none (no housing cost, e.g. in a home).",
         values=["rented", "owned", "usufruct_or_housing_right", "none"]),
    Term("housing_cost_base", "money", "Annual gross rent including ancillary costs if rented (Bruttomiete); annual rental value if "
         "owned or under usufruct or housing right (Mietwert, Eigenmietwert), for the whole dwelling before any sharing."),
    Term("rent_region", "enum", "Rent region of the municipality (Mietzinsregion 1, 2 or 3).", values=["region_1", "region_2", "region_3"]),
    Term("rent_ceiling_adjust_pct", "int", "Percent by which the canton raised or lowered the rent ceilings in the municipality, "
         "-10 to 10; 0 if none was requested (Art. 10 Abs. 1sexies ELG)."),
    Term("persons_in_household", "int", "All persons living in the dwelling, also those outside the calculation (Personen im Haushalt)."),
    Term("persons_in_calc", "int", "Persons in this calculation, including children counted (in die EL-Berechnung eingeschlossen). "
         "1 for one spouse of a separate calculation."),
    Term("wheelchair_needed", "bool", "A wheelchair-accessible flat is necessary (rollstuhlgängige Wohnung notwendig)."),
    Term("self_heating", "bool", "Tenant heats the rented flat himself and pays no heating costs to the landlord (Heizkostenpauschale)."),
    # health premium, up to three persons
    Term("premium_actual_1", "money", "Actual annual health premium of person 1 in the calculation (tatsächliche Prämie)."),
    Term("premium_average_1", "money", "Cantonal average premium for the age group of person 1 (Durchschnittsprämie)."),
    Term("premium_actual_2", "money", "Actual annual health premium of person 2; only used if persons_in_calc is at least 2."),
    Term("premium_average_2", "money", "Cantonal average premium for person 2."),
    Term("premium_actual_3", "money", "Actual annual health premium of person 3; only used if persons_in_calc is at least 3."),
    Term("premium_average_3", "money", "Cantonal average premium for person 3."),
    Term("premium_further_persons", "money", "Sum of recognised premiums of persons 4 and further; only used if persons_in_calc is at least 4."),
    Term("highest_premium_reduction", "money", "Highest cantonal premium reduction for the persons in the calculation "
         "(höchste Prämienverbilligung); usually not known, only matters for very small benefits."),
    # other expenses
    Term("childcare_fees_excl_meals", "money", "Childcare fees charged, without meals, which living needs already cover (Betreuungskosten)."),
    Term("childcare_subsidies", "money", "Subsidies reducing the childcare fees (Subventionen)."),
    Term("childcare_child_under_11", "bool", "The child in day care is under 11 (noch nicht 11. Altersjahr vollendet)."),
    Term("childcare_recognised_provider", "bool", "Care by a day-care centre, school-based care or day family (Kita, schulergänzende "
         "Betreuung, Tagesfamilie), necessary and documented."),
    Term("childcare_parent_condition", "bool", "The single parent or both parents work at the same time, or cannot fully provide "
         "the care for health reasons (Art. 16e Abs. 2 ELV)."),
    Term("other_recognised_expenses", "money", "Other recognised expenses: social insurance contributions, family maintenance "
         "payments made (Unterhaltsbeiträge), earning costs not already deducted from net income."),
    Term("mortgage_interest", "money", "Mortgage interest (Hypothekarzinsen); 0 if none."),
    Term("maintenance_rate_pct", "int", "Cantonal flat rate for building maintenance in percent of gross yield (Pauschalabzug)."),
    Term("maintenance_costs", "money", "Flat building maintenance in francs (Gebäudeunterhalt); give it or maintenance_rate_pct with "
         "property_gross_yield; never the actual costs; 0 if no property."),
    Term("property_gross_yield", "money", "Gross yield of the property: rental value and rent received (Bruttoertrag der Liegenschaft); 0 if no property."),
    # home
    Term("heim_daily_tax", "money", "Daily home tax charged (Tagestaxe, Heimtaxe pro Tag)."),
    Term("heim_daily_cap", "money", "Cantonal cap on the daily home tax (Begrenzung der Heimtaxe); same as heim_daily_tax if none."),
    Term("heim_personal_expenses", "money", "Annual amount for personal expenses set by the canton (persönliche Auslagen)."),
    Term("heim_tax_includes_care", "bool", "The daily tax of the home includes care costs of the helpless person (Pflegekosten in der Tagestaxe)."),
    Term("heim_drawdown", "enum", "Asset drawdown set by the canton for persons in a home (Vermögensverzehr im Heim), or statutory if unchanged.",
         values=["statutory", "one_fifth", "one_sixth", "one_seventh", "one_eighth", "one_ninth"]),
    # income
    Term("earned_income_claimant", "money", "Net earned income of the insured claimant(s), after contributions and earning costs "
         "(Erwerbseinkommen), including hypothetical income for voluntarily forgone work."),
    Term("earned_income_children", "money", "Net earned income of children in the calculation (Erwerbseinkommen der Kinder)."),
    Term("earned_income_spouse_no_el", "money", "Net earned income of a spouse without own EL entitlement (Ehegatte ohne Anspruch auf EL)."),
    Term("earned_income_iv_daily", "money", "Net earned income of an invalid person entitled to an IV daily allowance (IV-Taggeld)."),
    Term("iv_degree", "int", "Degree of invalidity in percent (IV-Grad)."),
    Term("iv_min_income_exempt", "bool", "No minimum income for the invalid person: non-earner assessed under Art. 28a Abs. 2 IVG, or "
         "works in a sheltered workshop (Werkstätte)."),
    Term("widow_has_minor_children", "bool", "The widow has minor children (minderjährige Kinder)."),
    Term("pensions_income", "money", "All pensions and periodic benefits: AHV, IV, occupational, child pensions, reduced advance "
         "pension as whole pension (Renten); without helplessness allowance and annuity with refund."),
    Term("annuity_payments", "money", "Payments of a life annuity with refund guarantee under contract (Leibrente mit Rückgewähr), without surplus share."),
    Term("other_income_full", "money", "Income counted in full: interest and rent received (Vermögensertrag), family allowances "
         "(Familienzulagen), maintenance received, annuity surplus share. Not the rental value of the own dwelling."),
    Term("helplessness_allowance", "money", "Annual helplessness allowance (Hilflosenentschädigung)."),
    # assets
    Term("assets_adults", "money", "Assets of the adults, or of the whole couple in a separate calculation: savings, loans granted, "
         "annuity surrender value (Rückkaufswert) (Vermögen)."),
    Term("assets_children", "money", "Assets of the children in the calculation (Vermögen der Kinder)."),
    Term("debts_other", "money", "Proven debts other than the mortgage on the property (nachgewiesene Schulden)."),
    Term("property_value", "money", "Value of property: tax value if self-occupied (Steuerwert), market value if not (Verkehrswert); 0 if none."),
    Term("property_self_occupied", "bool", "The property is owned by and lived in by someone in the calculation (selbstbewohnt)."),
    Term("mortgage_debt", "money", "Mortgage on the property (Hypothekarschuld)."),
    Term("property_high_allowance", "bool", "Higher allowance on the property applies: one spouse lives there, the other in a home; or a person "
         "with a helplessness allowance lives in a property of their own or of their spouse (Art. 11 Abs. 1bis ELG)."),
    Term("waived_assets_current", "money", "Waived assets (Verzichtsvermögen) after yearly reduction, counted in the calculation year; "
         "give it directly or give waiver1_*, waiver2_* and calc_year."),
    Term("assets_jan_1", "money", "Assets on 1 January of the benefit year (Vermögen am 1. Januar)."),
    Term("assets_at_start", "money", "Assets on the first day of the month the benefit is claimed from (Vermögen bei Anspruchsbeginn)."),
    Term("lower_income_credible", "bool", "Person credibly shows much lower income for the claim period than last year (Art. 23 Abs. 4 ELV)."),
    # waiver
    Term("waiver_event", "enum", "What the person did: disposed of assets (gift, sale; Veräusserung), spent excessively "
         "(übermässiger Verbrauch), unexplained decline without receipts (unbelegter Vermögensrückgang), voluntarily does not work "
         "(Verzicht auf Erwerb), does not pursue an income right such as maintenance (Verzicht auf Einkünfte), gave up usufruct "
         "or housing right (Art. 15e ELV), or nothing.",
         values=["none", "disposal", "excessive_use", "unexplained_decline", "forgone_work", "forgone_income_right", "gave_up_usufruct"]),
    Term("disposal_value", "money", "Value given up at the disposal: market value for property (Wert der Leistung)."),
    Term("disposal_consideration", "money", "Total received in return, including mortgage taken over and capitalised usufruct or "
         "housing right (Wert der Gegenleistung)."),
    Term("disposal_legal_obligation", "bool", "The person was legally obliged to dispose (rechtliche Verpflichtung)."),
    Term("assets_start_of_year", "money", "Assets at the start of a year, to test excessive use (Vermögen zu Jahresbeginn)."),
    Term("assets_used_in_year", "money", "Assets actually used in that year (tatsächlicher Vermögensverbrauch)."),
    Term("assets_used_justified", "money", "Part of the use justified by a recognised reason (Art. 17d Abs. 3 ELV), e.g. dentist, illness, upkeep, involuntary loss."),
    Term("waiver1_amount", "money", "Amount of the first waiver when made (Verzicht, Höhe)."),
    Term("waiver1_year", "int", "Calendar year of the first waiver."),
    Term("waiver2_amount", "money", "Amount of the second waiver; 0 if none."),
    Term("waiver2_year", "int", "Calendar year of the second waiver; same as the first if none."),
    Term("calc_year", "int", "Calendar year of the benefit, for reducing waivers (Bezugsjahr)."),
    # personal conditions
    Term("entitlement_basis", "enum", "Basis of the claim (Art. 4 ELG): old-age pension; widow(er) pension before reference age; orphan pension; "
         "would have old-age pension but for minimum contribution; would have survivor pension but for minimum contribution; IV pension; "
         "IV helplessness allowance; IV daily allowance for 6 months; would have IV pension but for minimum contribution; "
         "separated or divorced with additional pension; none.",
         values=["old_age", "survivor", "orphan", "would_have_old_age", "would_have_survivor", "iv_pension", "iv_helplessness",
                 "iv_daily_6m", "would_have_iv", "separated_additional", "none"]),
    Term("nationality_group", "enum", "Swiss; EU/EFTA under Regulation 883/2004; other state with a social security agreement giving "
         "extraordinary pensions (e.g. USA, Canada, Turkey, Bosnia; Sozialversicherungsabkommen); other foreigner; refugee or stateless.",
         values=["swiss", "eu_efta", "treaty_state", "other_foreign", "refugee_stateless"]),
    Term("old_age_replaces_iv_or_survivor", "bool", "The old-age pension replaces an IV or survivor pension (ablösende Altersrente)."),
    Term("resides_in_switzerland", "bool", "Domicile and habitual residence in Switzerland, and lawful stay for foreigners (Wohnsitz und gewöhnlicher Aufenthalt)."),
    Term("years_in_switzerland", "real", "Uninterrupted years in Switzerland immediately before the claim (Karenzfrist); a stay abroad "
         "of over 3 months restarts the count on return."),
    # dates
    Term("application_date", "date", "Date the EL application was filed (Anmeldung)."),
    Term("heim_entry_date", "date", "Date of entry into the home or hospital (Heimeintritt)."),
    Term("heim_entry_within_6m", "bool", "EL application within 6 months after entry into a home; derived from the dates, or state false if none."),
    Term("pension_application_date", "date", "Date the AHV or IV pension was applied for (Anmeldung für die Rente)."),
    Term("pension_entitlement_start", "date", "First day of the pension entitlement (Rentenberechtigung)."),
    Term("pension_decision_date", "date", "Date the pension decision was served (Zustellung der Verfügung)."),
    Term("pension_decision_within_6m", "bool", "EL application within 6 months after the pension decision was served; derived from the dates, or state false if none."),
    Term("change_kind", "enum", "Change to a running EL (Art. 25 ELV): change of persons without pension effect; change of pension; "
         "higher excess of expenses; lower excess of expenses; periodic review.",
         values=["persons", "pension", "excess_up", "excess_down", "periodic_review"]),
    Term("change_date", "date", "Date the change occurred (Eintritt der Änderung)."),
    Term("report_date", "date", "Date the change was reported (Meldung)."),
    Term("decision_date", "date", "Date of the new decision (neue Verfügung)."),
    Term("condition_lapsed_date", "date", "Date a condition of entitlement fell away, e.g. assets above the threshold (Wegfall der Voraussetzung)."),
    Term("recalc_done_this_year", "bool", "EL was already recalculated this year for asset drawdown (Neuberechnung wegen Vermögensverzehrs)."),
    Term("last_recalc_year", "int", "Year of the latest recalculation for asset drawdown."),
    # abroad
    Term("abroad_departure_date", "date", "Day of leaving Switzerland (Ausreise); that day does not count as abroad."),
    Term("abroad_return_date", "date", "Day of return to Switzerland (Einreise); that day does not count as abroad."),
    Term("abroad_prior_days_in_year", "int", "Days already spent abroad earlier in the calendar year of departure (Tage ohne Ein- und Ausreise)."),
    Term("abroad_important_reason", "bool", "Important reason (wichtiger Grund, Art. 1a ELV): training requiring it, illness or accident preventing return, force majeure. A visit or holiday is not."),
    # repayment
    Term("death_date", "date", "Date of death of the beneficiary (Todestag)."),
    Term("estate_net_value", "money", "Net estate at the date of death (Netto-Nachlass); property at market value."),
    Term("el_received_total", "money", "EL lawfully received in total, still reclaimable."),
    Term("spouse_survives", "bool", "A spouse survives the deceased beneficiary (überlebender Ehegatte)."),
    Term("repay_needs_property_sale", "bool", "Repayment requires selling property (Verkauf einer Liegenschaft)."),
    Term("heirs_knowledge_date", "date", "Date the EL office learned of the claim against the estate (Kenntnis)."),
    Term("payment_date", "date", "Date a given benefit was paid out (Entrichtung, Auszahlung)."),
    Term("unlawful_amount", "money", "EL unlawfully received (unrechtmässig bezogene Leistungen)."),
    Term("good_faith", "bool", "Received in good faith (guter Glaube)."),
    Term("great_hardship", "bool", "Repayment would be a great hardship (grosse Härte)."),
    Term("knowledge_date", "date", "Date the EL office learned of the unlawful payment (Kenntnis)."),
    Term("criminal_longer_limit", "bool", "The claim stems from a crime with a longer limitation period (strafbare Handlung)."),
    # illness costs
    Term("illness_costs", "money", "Recognised illness and disability costs claimed (Krankheits- und Behinderungskosten)."),
    Term("income_surplus", "money", "Excess of income over expenses in the annual calculation (Einnahmenüberschuss); give it if stated, "
         "otherwise it follows from the calculation; 0 for EL recipients.", tol=2.0),
    Term("he_degree", "enum", "Degree of IV or accident helplessness allowance at home, for the higher illness cost ceiling; couples give the combination.",
         values=["none", "medium", "severe", "couple_both_severe", "couple_both_medium", "couple_severe_and_medium",
                 "couple_one_severe", "couple_one_medium"]),
    Term("full_orphan", "bool", "The person at home is a full orphan (Vollwaise)."),
    # procedure and competence
    Term("processing_days", "int", "Days since the EL application without decision (Bearbeitungsdauer)."),
    Term("cooperated_fully", "bool", "The applicant fully met the duty to cooperate (Mitwirkungspflicht)."),
    Term("claim_appears_proven", "bool", "The claim appears proven (Anspruch nachgewiesen)."),
    Term("heim_in_other_canton", "bool", "Person entered a home or similar in another canton (ausserkantonaler Heimeintritt)."),
    Term("heim_entry_from_abroad", "bool", "Person entered the home directly from abroad."),
    # lookups
    Term("legal_parameter", "enum", "Which fixed legal figure is asked for; read its value in legal_parameter_value. Names say the unit (_days, _months, _years, _share, else francs).",
         values=list(PARAMETERS)),
    Term("legal_item", "enum", "Which item is asked about; read how the law treats it in legal_item_value. Prefixes: income_, expense_, "
         "counter_ (counts as consideration), justify_ (justifies asset use), illness_ (reimbursable), valuation_, debt_, waiver_, finance_.",
         values=list(ITEMS)),
    # derived: parameters
    Term("legal_parameter_value", "real", "Value of the legal_parameter in the year.", input=False),
    Term("legal_item_value", "real", "Treatment of the legal_item: share counted, or 1 yes / 0 no.", input=False),
    # derived: expenses
    Term("living_needs", "money", "Recognised general living needs (allgemeiner Lebensbedarf).", input=False),
    Term("housing_cost_gross", "money", "Housing cost with flat ancillary or heating costs, whole dwelling (Bruttomiete).", input=False),
    Term("rent_ceiling", "money", "Rent ceiling applicable to this calculation (Höchstbetrag Miete), with wheelchair supplement.", input=False),
    Term("rent_recognised", "money", "Rent recognised: own share of housing cost up to the ceiling (anerkannte Miete).", input=False),
    Term("premium_recognised_1", "money", "Recognised premium of person 1: actual, at most the average.", input=False),
    Term("premium_recognised_2", "money", "Recognised premium of person 2.", input=False),
    Term("premium_recognised_3", "money", "Recognised premium of person 3.", input=False),
    Term("premium_recognised", "money", "Total recognised health premiums (Betrag für die Krankenpflegeversicherung).", input=False),
    Term("premium_actual_total", "money", "Total actual premiums of the persons in the calculation.", input=False),
    Term("childcare_net", "money", "Net childcare costs: fees without meals less subsidies (Netto-Betreuungskosten).", input=False, signed=True),
    Term("childcare_qualifies", "bool", "All conditions for recognising childcare costs are met.", input=False),
    Term("childcare_recognised", "money", "Childcare costs recognised.", input=False),
    Term("property_costs", "money", "Mortgage interest and maintenance recognised, up to gross yield.", input=False),
    Term("heim_tax_recognised", "money", "Annual home tax recognised (Heimtaxe).", input=False),
    Term("recognised_expenses", "money", "Total recognised expenses (anerkannte Ausgaben).", input=False, tol=2.0),
    # derived: income
    Term("earned_allowance", "money", "Allowance on earned income in this case (Freibetrag).", input=False),
    Term("minimum_income", "money", "Minimum income counted for a partly invalid person or a widow (Mindesteinkommen).", input=False),
    Term("earned_base", "money", "Earned income above the allowance, before the two-thirds.", input=False),
    Term("earned_two_thirds", "money", "Two thirds of earned_base.", input=False, tol=1.0),
    Term("earned_spouse_counted", "money", "Earned income of a spouse without EL, 80 percent.", input=False),
    Term("rental_income", "money", "Rental value or housing right counted as income (Mietwert als Einnahme).", input=False),
    Term("annuity_counted", "money", "Annuity with refund counted, 80 percent.", input=False),
    Term("helplessness_counted", "money", "Helplessness allowance counted as income.", input=False),
    Term("counted_income", "money", "Total counted income (anrechenbare Einnahmen).", input=False, tol=2.0),
    # derived: assets
    Term("asset_allowance", "money", "General allowance on assets in this case (Vermögensfreibetrag).", input=False),
    Term("property_allowance", "money", "Allowance on the self-occupied property in this case.", input=False),
    Term("property_net_counted", "money", "Value of the property counted after allowance and mortgage.", input=False),
    Term("net_assets_counted", "money", "Assets counted after all allowances, whole unit (anrechenbares Vermögen).", input=False),
    Term("net_assets_share", "money", "Part of the net assets attributed to this calculation (half, or 3/4 and 1/4 for a split couple with a property).", input=False),
    Term("drawdown", "money", "Asset drawdown counted as income (Vermögensverzehr).", input=False, tol=1.0),
    Term("threshold_assets", "money", "Net assets tested against the threshold, without own property and its mortgage (Reinvermögen).", input=False, signed=True),
    Term("asset_threshold", "money", "Asset threshold (Vermögensschwelle, Eintrittsschwelle) of the adults.", input=False),
    Term("threshold_met", "bool", "Net assets are below the threshold.", input=False),
    Term("threshold_test_date", "date", "Date whose assets are tested against the threshold (massgebender Tag).", input=False),
    Term("assets_for_calculation", "money", "Assets that count in time for the annual calculation (zeitlich massgebendes Vermögen).", input=False),
    # derived: result
    Term("expense_surplus", "money", "Expenses less income; negative is an income surplus (Ausgabenüberschuss).", input=False, tol=2.0, signed=True),
    Term("annual_el", "money", "Annual EL before checking entitlement conditions (jährliche EL).", input=False, tol=2.0),
    Term("monthly_el", "money", "Monthly EL, rounded up to the franc (EL pro Monat).", input=False, tol=0.005),
    # derived: entitlement
    Term("karenz_required_years", "int", "Waiting period that applies, in years (Karenzfrist).", input=False),
    Term("karenz_met", "bool", "Waiting period served.", input=False),
    Term("personal_conditions_met", "bool", "Personal conditions of Art. 4-6 ELG met, without the asset threshold.", input=False),
    Term("el_entitled", "bool", "Personal conditions and the asset threshold are both met.", input=False),
    # derived: dates
    Term("application_month_start", "date", "First day of the application month.", input=False),
    Term("heim_entry_month_start", "date", "First day of the month of entry into the home.", input=False),
    Term("pension_application_month_start", "date", "First day of the month of the pension application.", input=False),
    Term("el_start_date", "date", "Start of the EL entitlement (Anspruchsbeginn).", input=False),
    Term("change_month_start", "date", "First day of the month of the change.", input=False),
    Term("change_next_month_start", "date", "First day of the month after the change.", input=False),
    Term("report_month_start", "date", "First day of the month of the report.", input=False),
    Term("decision_next_month_start", "date", "First day of the month after the new decision.", input=False),
    Term("change_effective_date", "date", "Date from which the EL is changed (Anpassung).", input=False),
    Term("el_end_date", "date", "Last day of the entitlement after a condition fell away (Erlöschen).", input=False),
    Term("el_reclaim_from_date", "date", "First day from which EL paid is unlawful after a condition fell away.", input=False),
    Term("recalc_possible", "bool", "A recalculation for asset drawdown is possible now.", input=False),
    Term("recalc_next_date", "date", "Earliest date of the next recalculation for asset drawdown.", input=False),
    # derived: abroad
    Term("abroad_days", "int", "Days of this stay abroad, without the days of departure and return.", input=False),
    Term("abroad_over_limit", "bool", "Over 90 days in one stay or in a calendar year.", input=False),
    Term("abroad_stop_day90_month", "date", "First day of the month holding the 90th day abroad.", input=False),
    Term("abroad_stop_day91_month", "date", "First day of the month holding the 91st day abroad.", input=False),
    Term("abroad_return_month_start", "date", "First day of the month of return.", input=False),
    Term("abroad_return_next_month_start", "date", "First day of the month after return.", input=False),
    Term("abroad_day365_next_month_start", "date", "First day of the month after the 365th day abroad.", input=False),
    Term("el_suspended_abroad", "bool", "The stay abroad suspends the EL (Einstellung).", input=False),
    Term("el_suspension_date", "date", "First day without EL because of the stay abroad.", input=False),
    Term("el_resume_date", "date", "First day with EL again after the stay abroad.", input=False),
    # derived: waiver
    Term("disposal_waiver_amount", "money", "Waiver from a disposal: value less consideration if below 90 percent (Verzicht).", input=False),
    Term("excess_use_limit", "money", "Allowed asset use in the year (zulässiger Vermögensverbrauch).", input=False),
    Term("excess_use_amount", "money", "Waiver from excessive use in the year.", input=False),
    Term("waiver_type", "enum", "Result of a waiver: asset waiver (Vermögensverzicht), income waiver (Einkommensverzicht) or none (keine Anrechnung).",
         input=False, values=["asset", "income", "none"]),
    # derived: repayment and illness
    Term("estate_valuation_date", "date", "Date at which the estate is valued (Bewertung des Nachlasses).", input=False),
    Term("repay_heirs_amount", "money", "Repayment of lawfully received EL from the estate (Rückerstattung).", input=False),
    Term("repay_heirs_deadline_months", "int", "Months to pay after the decision is final.", input=False),
    Term("repay_heirs_lapse_date", "date", "Date a repayment claim on the estate lapses for a given payment (Verwirkung).", input=False),
    Term("repay_unlawful_due", "money", "Unlawfully received EL to repay after remission (Erlass).", input=False),
    Term("repay_unlawful_lapse_date", "date", "Date the repayment claim lapses for a given payment (Art. 25 Abs. 2 ATSG), without crime.", input=False),
    Term("illness_cost_ceiling", "money", "Minimum yearly ceiling a canton must allow for illness costs (Höchstbetrag, Mindestwert).", input=False),
    Term("illness_reimbursable", "money", "Illness costs above the income surplus, before any ceiling.", input=False),
    Term("illness_reimbursed", "money", "Illness costs reimbursed (Vergütung).", input=False),
    # derived: procedure
    Term("advance_due", "bool", "Advance payments are due (Vorschussleistungen).", input=False),
    Term("competent_canton", "enum", "Competent canton: of current domicile, of domicile before the home, or where domicile is founded after coming from abroad (Zuständigkeit).",
         input=False, values=["current_domicile", "domicile_before_heim", "domicile_founded"]),
]

TERMS = {t.name: t for t in _t}
