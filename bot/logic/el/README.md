# EL rules

Swiss supplementary benefits law (Ergänzungsleistungen, EL) as Z3 rules over `bot/logic/engine.py`, as a prototype to learn how far hard logic carries.

`uv run bot/logic/el/cases.py` runs the test cases, without model calls. It exits 0 even when cases fail.

| File | Content |
| --- | --- |
| `figures.py` | Amounts by year 2021-2025 with their articles; tables `PARAMETERS` and `ITEMS` |
| `terms.py` | The vocabulary |
| `rules.py` | Rules, each with its source; calendar helpers as derivations |
| `cases.py` | FEAS Fachausweis EL papers 2021-2024 (not in the public repository) |

Sources: ELG and ELV of the year asked, ATSG, WEL as of 1 January 2025 with Nachtrag 14. WEL is the 2025 text for all years: earlier directive versions were not used.

## Covered

- Annual calculation at home and in a home, for a single person, a couple together, a family with children, and a couple calculated separately (one run per spouse).
- Expenses: living needs, rent ceilings by region, household and wheelchair, flat ancillary and heating costs, sharing with persons outside the calculation, premium per person, childcare, property costs up to gross yield, home tax with cap, personal expenses.
- Income: earned income with allowance, spouse at 80 percent, IV daily allowance in full, minimum income (Art. 14a, 14b ELV), pensions, annuity with refund, rental value, helplessness allowance.
- Assets: allowances, property allowance, mortgage ceiling, order of deduction (Art. 17 ELV), drawdown, cantonal drawdown in a home, split of assets for a couple.
- Waiver: disposal under 90 percent, excessive use in one year, yearly reduction over several waivers, type of waiver.
- Entitlement: Art. 4-6 ELG, waiting periods, asset threshold.
- Dates: start (Art. 12 ELG, Art. 22 ELV), change (Art. 25 ELV), end, stays abroad (Art. 1, 1a ELV; 90th day until 2022, 91st from 2023), recalculation once a year.
- Illness cost ceilings and reimbursement, repayment by heirs, repayment of unlawfully received EL with remission, limitation dates, advances after 90 days, competent canton.
- About 60 fixed figures and 70 item treatments, through two lookups (see below).

## How rules are encoded

- **Open facts.** Nothing has a default. A missing fact leaves the result `open`, and the engine names the input. `cases.py` states absent facts as 0 or false (`NO_OTHER`).
- **Exceptions.** An exception sits inside the rule as an `If` on its own fact, with the base value in the other branch, for example the cantonal drawdown over the statutory one. A fact that only matters in the branch not taken need not be stated, so `determined` survives partial facts. Where a rule depends on a kind of case, it uses one `Implies` per kind.
- **Bounds instead of values.** Where the law sets a limit, the term gets a bound, not a value: a lower excess takes effect "at the latest" after the new decision; a canton may allow more than the minimum illness ceiling. The answer stays open unless the bound decides it.
- **Minimum benefit.** The top cantonal premium reduction is rarely known. The rule `reduction_bound` assumes it does not exceed the actual premium, so a large excess fixes the benefit without it, and a small one stays open, as in WEL Anhang 13.3. This is an assumption, not law.
- **No products of variables.** Fractions, sharing (k/n) and percentages are chains of `If` over small integers or enums.
- **Lookups.** `legal_parameter` + `legal_parameter_value` and `legal_item` + `legal_item_value` carry the fixed figures and treatments, one rule per entry with its own source. They answer questions such as "the allowance for a couple is X" or "family allowances count at Y".
- **Dates.** Derivations turn dates into month starts and day counts before solving; the Z3 rules only compare them.

## Left out

| Gap | Why |
| --- | --- |
| Bridging benefits (ÜLG) | Out of scope |
| Vocabulary size | 199 terms (117 inputs), against the 30-60 asked. The lookups already replaced about 130 terms. The scope does not fit in 60; a split into smaller domains would need an engine or pipeline decision |
| Children outside the calculation (Art. 9 Abs. 4 ELG, Art. 8 ELV, Rz 3124.04-06) | Needs two calculations compared; a pipeline step, not one solve |
| Separate calculation for children and orphans (Art. 6, 7 ELV; Rz 3143) | Same; only joint calculation is covered. A child's own threshold of 50 000 is only a figure |
| Couple split: pooling and halving income, sharing expenses | The caller does it before stating facts: terms hold one spouse's part |
| Excessive use over several years, living-cost flat (Rz 3533.14, Anhang 8) | One year at a time; the caller sums years and states justified use |
| 5-year waiting period cap (Art. 9 Abs. 1bis ELG) | Needs the minimum pension, outside the corpus sources read |
| Denial (Art. 8 ELG), Heim with rental value (Rz 3.3.9), part-time stays in a home (Art. 25 Abs. 1 Bst. bbis ELV), reduction delay of 6 months (Art. 25 Abs. 4 ELV), default interest, payment rules (Art. 21a ELG) | Not reached; no exam point depends on them |
| Mixed couples (one old-age pensioner, one invalid person), Art. 11 Abs. 1ter ELG | `beneficiary_type` takes one value; the caller decides |
| Per-person minimum benefit (Rz 3720.03), rounding after the premium (Rz 3730.01) | Simplified to the total |
| Transitional law of the 2021 reform | Not encoded |
| Open concepts: "zumutbar", important reason, necessary childcare, significant decline, great hardship, good faith | Stay inputs: the caller, and so the language model, decides them |
| Year of a leap year in the home tax | 365 days as in WEL Anhang 13 |

## What a pass means

A pass says that the rules give the official result from facts I mapped by hand. Mapping is part of the exam skill, and I made those decisions: the waiver event, the years a stay abroad restarts, whether a pensioner is under an important reason. A language model will have to make them too, so these results are an upper limit.

Some tasks also ask for explanation or advice (2022.6, 2022.8, 2024.8), which the rules support with sources but do not write. 2021.7.1 is tested by the two assets values around the date, not by a search for the date. Task 2024.8 and a few others check the cited source as well.

Result on 2021-2024: see the summary printed by `cases.py`.

## Official solution and the law differ

Rules were left as read; the cases are marked in `cases.py`.

1. **2023.2f (fails).** A loss certificate of CHF 20 000 for tax debts "cannot be counted as debt": official false. Art. 17 Abs. 1 ELV deducts proven debts, and Rz 3444.01 WEL lists exclusions that do not include it. I find no basis for the official answer in ELV or WEL; case law may have one.
2. **2023.3.3 (fails).** Stays abroad "with entry days taken out" until 31.10.2023, so return is 01.11., and Art. 1 Abs. 3 ELV resumes on 01.12. The official option says 01.11. The stop date (30.09.) agrees.
3. **Line rounding (all calculations, no failure).** Official solutions truncate lines to the franc: 666, 12 073, 1 333, 333, interest 22 on 22.50. The law only rounds the monthly amount up (Art. 21a ELV). The rules stay exact and the affected terms have a tolerance (`tol`) of 1 or 2 francs, so official lines are `entailed`. Monthly amounts agree in all four papers. They could differ by a franc in a rare case.
4. **2021.7.1.** Official: threshold met on 01.04.2021, with an application on 24.06.2021 and no stated entry into the home. Under Art. 12 ELG and Art. 2 Abs. 2 ELV assets are tested on the first of the claim month, which is 01.06. unless the home entry was within 6 months. 01.04. needs an assumed entry in April. The case tests the assets around the date; `Threshold date` shows both readings.
5. **2024.4 (no failure).** Art. 9 Abs. 1 ELG read alone sets a minimum benefit even with an income surplus. I follow Art. 14 Abs. 6 ELG and Rz 2520.01 WEL: no annual EL. The official solution stops at the surplus. It also does not test whether the child falls outside the calculation (Art. 9 Abs. 4 ELG).
6. **WEL against ELV.** WEL Anhang 13.3 (2025) uses an ancillary flat of 3060, whereas Art. 16a Abs. 3 ELV and Rz 3235.03 imply 3480 from 2025. No effect there: the ceiling applies.
7. **2022.3.1 (fails).** Couple with children of 4 and 13: official 46 875 gives the 4-year-old the first-child amount. Rz 3224.04 WEL (in force since 18.11.2020) and the examples in Anhang 10.1 rank all children by age over both groups, so the 4-year-old is the second child: 29 415 + 10 260 + 6 000 = 45 675, which is not among the options. The 2025 paper follows the WEL. The rule first followed the 2022 solution (two separate series) and was fixed on 2026-11-17, after the 2025 item 2.5 showed the error: EL runs after that date are no clean measure on that item.

Child amounts from the third rank on are kept exact (7590 × 25/36 = 5270.83); the AHV/IV leaflet 5.01 shows them rounded (5270, 4390, 3660). The rounding rule was not found.

The tick marks of 2022 task 2 and 2024 task 1 (10 points) are missing from `past_passages.jsonl`, so those cases show the rules' answers but count as `NO KEY`.

## Engine

- `_read` raises `ValueError` on a date term that a model leaves below 1 (`date.fromordinal`). Worked around with the rule `calendar_range`.
- `Derivation.fn` does not get the year, so year-dependent calendar work needs two derived terms (`abroad_stop_day90_month`, `abroad_stop_day91_month`), or a `calc_year` input.
- No list-valued facts: premiums use three fixed slots, waivers two.
- General statements (`Problem.general`, tests in `general_cases.py`): a counterexample counts only if the rules force the opposite once all its inputs are fixed; otherwise the result is `open`, since a rule gap could be all it shows. Amounts cannot be negative in this search, except terms marked `signed`. A rule missing an exception gives a false `holds`.
- Limits of general statements: conditions compare a term with a value, not with another term, and calendar derivations do not run because they need given dates.
- A term that is both a fact and derived works only if both agree, and two derivations of one term would overwrite each other.
