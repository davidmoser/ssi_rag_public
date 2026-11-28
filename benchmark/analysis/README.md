# Perfect retrieval, context only, stronger model (2026-11-20, phase 6 steps 4-6)

`phase6.py`, tables in `phase6/results.md`. The same 394 development items as steps 2-3; one run per variant,
paired per item against the mean of the two baseline runs (83.0), exam-weighted, ± standard error. A variant's change
is also split by the step 3 cause of the baseline's lost points.

| System | Score | Difference to the baseline | Better / worse items |
|---|---|---|---|
| haiku-dense-rag (baseline, 2 runs) | 83.0 | | |
| haiku-dense-gold (step 4: the articles the solution cites added, uncut) | 82.5 | -0.5 ± 1.3 | 33 / 35 |
| haiku-dense-only (step 5: answer from the passages alone) | 73.0 | -10.0 ± 1.7 | 20 / 87 |
| opus-dense-rag (step 6: Opus 5.5 with the same passages) | 91.8 | +8.8 ± 1.8 | 70 / 20 |

1. **Perfect retrieval of the cited articles changes nothing measurable.** 95 items cite an article with its act in
   the solution; in 79 of them the dense search had already put every cited article among the passages (baseline 91
   there). Only 15 items got an article they did not have: 71.9 -> 75.0 on these (Art. 54 ATSG, Art. 66 MVG, Art. 11
   ELG gained), about +0.3 points over all items. The step 3 search misses are mostly not Fedlex articles: directive
   Rz, yearly figures and tables, methods. The items whose prompt did not change are a third baseline run: they moved
   -0.7 ± 1.7, and single subjects by up to 5 points (AHV -5.4, EL -5.2 with unchanged passages), the noise level of
   one run per subject.
2. **Context only costs 10 points: the model's own knowledge carries a large part of the score.** The answer says
   "nicht in den Quellen gefunden" on 172 of 394 items. The loss is where the solution cites no article (-12.7 ± 2.0;
   with a cited article -1.6 ± 2.7): Soziale Sicherheit -33 (system, history, politics questions), multiple choice
   -56, fill-in -28. Most of it falls on items the baseline answered fully (-5.7 of the -10.0). The search
   finds the law where a question turns on an article; it does not carry the background an exam candidate knows.
3. **The stronger model is the lever: Opus +8.8 ± 1.8, half of what Haiku loses.** By the step 3 cause: of the 8.0
   answer points Opus recovers 5.4, of the 4.6 search points 3.2 (it knows the rules the search missed), of the
   grader points 0.6, material 0.1; it loses 0.7 on items the baseline had full. Every subject gains (AHV +15,
   Koordination +14 to 100, MV +11, ALV +11, BV +10), Soziale Sicherheit stays the weakest (81). What Opus still
   loses (8.2) is mostly the benchmark (grader and the split-item points bug, 2.3) and material (1.0) besides real
   misses. One Opus run; the paired error includes the item noise.
   **Opus's own losses by cause** (`lost_points.py --set opus`, `lost_points/compare_opus.md`; 51 items below full
   points, classified like step 3, 19 checked by hand, Haiku's classifier agreed on 16). Same passages, prompt and
   grader; only the answering model differs. Points of 100:

   Exam points lost (of 100), by why:

   | Why points were lost | Haiku | Opus |
   |---|---|---|
   | The right rule was in the passages, but the bot applied it wrongly | 8.0 | 2.8 |
   | The right rule was not in the passages | 4.6 | 1.7 |
   | The grader or the official solution was wrong | 2.9 | 2.0 |
   | The question needs an exam annex or current politics the bot can't have | 1.1 | 1.2 |
   | Right method, wrong number | 0.4 | 0.5 |
   | **Total lost** | **17.0** | **8.2** |

   Counts of lost answers and shares: `lost_points/compare_opus.md`.

   On the 23 items Haiku lost mainly to search, Opus gets 16 fully right (4.8 -> 1.4): it knows what the search
   missed. On the 39 answer items, 21 fully right (7.4 -> 2.4). Material (exam annex tables, 2024 parliamentary
   business) stays at 1.2. Of Opus's 2.0 grader points 1.4 are the split-item points bug (2023 BV, a full answer
   scored 0.5), so with the bug fixed Opus would be near 93. What remains of Opus's answer misses is like Haiku's,
   only rarer: a rule found and then not applied (Art. 37 Abs. 4 AVIV, Art. 24 Abs. 3 AVIG), a term misread
   (sekundäre Risikobegrenzung), the right reason only in a fallback list, Ferien counted twice in a wage. Its search
   misses are the same as Haiku's (Art. 66 MVG, Anhang HVI 14.03 cut at 2,500 characters, the HVI lists).
4. **Opus from the sources alone** (`opus-dense-only`, step 5's prompt with Opus, run 2026-11-23/24 in three parts
   around the usage limits): **88.0**, -3.8 ± 1.2 against `opus-dense-rag` (15 items better, 35 worse), +15.0 ± 2.0
   against `haiku-dense-only`. Same passages throughout; points of 100:

   | | own knowledge allowed | sources only | difference |
   |---|---|---|---|
   | Haiku 5.5 | 83.0 | 73.0 | -10.0 ± 1.7 |
   | Opus 5.5 | 91.8 | 88.0 | -3.8 ± 1.2 |

   Opus says "nicht in den Quellen gefunden" on 149 items (Haiku 172), but mostly for a side point and still answers
   the question; it loses most in UV (-8.7), Recht (-8.8) and EO/FZ (-6.4), and nothing in ALV. So Opus reads and
   applies the same passages far better than Haiku (+15 with sources only), and its memory adds less than Haiku's.
   An instruction cannot remove a model's knowledge, so "sources only" is a lower bound on what memory contributes.
5. **Cost.** Opus on the 394 items took about 1.6 five-hour windows and 22% of the week (one Haiku run 11% and 1-2%):
   about 15 times Haiku per item.


# Lost points by cause, haiku-dense-rag on development items (2026-11-19, phase 6 step 3)

`lost_points.py`, output in `lost_points/` (`results.md` the tables, `items.jsonl` the material per item and run,
`causes.jsonl` Haiku's cause, `hand.jsonl` the hand check). The two baseline runs of `haiku-dense-rag` on the 2024
development items plus the 2023 BV paper (394 items, 83.0): 98 items below full points in a run, 166 item-runs, 115.6
of 679 weighted points lost (17.0%, mean of the runs). One cause per item-run, first by Haiku (medium effort) from the
prompt with its passages, the answer, the official solution, the grader's reasoning and a script check of the cited
articles; 39 item-runs checked by hand (the 30 largest losses and a random 11 of the rest; Haiku agreed on 34; the
hand cause wins).

| Cause | Item-runs | Points of 100 lost | Share of lost |
|---|---|---|---|
| answer: the rule was in the passages or is basic, but misread, misapplied or left out | 76 | 8.0 | 47% |
| search: the decisive rule was not in the passages | 38 | 4.6 | 27% |
| grader or solution (benchmark) | 42 | 2.9 | 17% |
| material the bot cannot have (annex tables, current politics) | 5 | 1.1 | 6% |
| figure or calculation with the right method | 5 | 0.4 | 3% |

1. **Answer misses are the largest cause, not search.** In 49 of the 76 answer item-runs Haiku judged the rule to be
   plainly in the passages (21 partly). Typical: the right article quoted, then not applied (Art. 27 Abs. 3 AVIG,
   Art. 34a AHVV, the age rule for Hilflosigkeit of a child), the order of steps wrong (AHV contributions of the
   self-employed), an element left out (contributions on the EO allowance). Steps 5 and 6 will show whether a stronger
   model or a checking pass fixes these.
2. **Search misses: 4.6 points**, of which about 0.6 because passages are cut at 2,500 characters
   (`max_chars` in `bot/steps.py`; the Art. 10 ELG premiums in Abs. 3, the CHF 2,500 cap in Anhang HVI 14.03). The rest
   are single provisions the dense search did not find (Art. 66 MVG, Art. 38 Abs. 4 ATSG, Art. 54 ATSG,
   Erziehungsgutschriften and Jugendjahre in the AHV pension case). Only 28 lost item-runs cite an article with its
   act in the official solution, so step 4 (perfect retrieval) can only measure a small part of this.
3. **A benchmark bug: 1.1 points.** Items made by splitting a question into parts (`weight_source: scaled`) keep the
   whole question's points in `points`, which the grader takes as the maximum: a perfect answer to 2023 BV 3.3-b gets
   3 of the stated 6, so 0.5. 12 items of 2023 BV, also 2022 AHV 2.2-a/b/c and 2019 BV 5.7; 7.7 weighted points here.
   The 2025 test set has no scaled item with this mismatch (one printed item, BV 2.4-b, states 1 point for 0.5
   itemised). Fix in a new benchmark version (points per part). The other grader losses are strictness (a defensible
   alternative not in the solution) and solutions that differ from a defensible method.
4. **Concentrated.** The 10 largest items carry 40 of the 116 lost points; the AHV pension calculation (2024 AHV 8,
   14 points, needs the pension and revaluation tables and Erziehungsgutschriften) alone 8.9, BV 4.1 (projection of
   retirement savings) 7.7. Calculation cases are where most points go, though the cause there is the method, not
   the arithmetic.
5. **Noise.** 30 items lost points in only one run (13 points); of the 68 lost in both, 50 got the same cause twice.

# Misses by cause (2026-11-10)

Why points were lost, per item, for two reference runs:
- `misses_haiku-web_de.json`: `haiku-web`, full run of 2026-11-02, German items. 136 of 433 items below full points,
  172.4 of 680 points lost (score 74.6).
- `misses_opus-memory.json`: `opus-memory`, 100-item sample of 2026-10-30, all languages. 19 items below full points,
  18.8 of 179.75 points lost (score 89.5).

Method: five Opus agents read each miss (question, official solution, marking notes, answer, grader explanation). Each
item got one primary cause, a secondary cause, the fix most likely to have prevented the loss, a one-sentence note and a
confidence (`high` 76, `medium` 54, `low` 6 for haiku-web). The labels come from the model's own knowledge, without
search, and none were checked by hand. `web_calls` = web searches and fetches Haiku made on the item.

These are 2025 benchmark items. Use the totals to choose a direction; do not build from the notes on single items. A
change made after reading them is no clean measure.

## haiku-web, German

| Cause | Items | Points lost | Share of lost |
|---|---|---|---|
| rule: unknown or misremembered rule, article, Rz, practice | 96 | 136.6 | 79% |
| figure: wrong amount or wrong year | 10 | 9.3 | 5% |
| incomplete: elements left out | 8 | 9.0 | 5% |
| grader too strict | 11 | 7.7 | 4% |
| misread the question | 5 | 5.2 | 3% |
| solution questionable | 4 | 2.9 | 2% |
| application of a known rule | 2 | 1.8 | 1% |
| calculation | 0 | 0 | 0% |

| Likely fix | Items | Points lost | Share of lost |
|---|---|---|---|
| retrieval of the right text | 102 | 130.6 | 76% |
| calculator (AHV pension, one task) | 1 | 12.0 | 7% |
| none (grader, solution) | 15 | 10.6 | 6% |
| table of yearly figures | 9 | 8.3 | 5% |
| more careful reasoning | 7 | 7.5 | 4% |
| answer format | 2 | 3.5 | 2% |

Rule misses by subject (points): AHV 28.7, EL 20.1, IV 16.8, BV 16.7, ALV 12.5, UV 10.8, EO/FZ 10.5, MV 7.5, Recht 7.0,
Koordination 6.0. In Soziale Sicherheit the losses are grader and incompleteness, not rules.

## opus-memory, sample

Rule 10.8 points (57%), grader 2.5, incomplete 2.0, figure 2.0, application 1.0, misread 0.5. Likely fix: retrieval
10.8, figures table 2.0, answer format 2.0, reasoning 1.5, none 2.5. The losses are concentrated in AHV, MV and EO/FZ.

## What it says

1. **Haiku's gap is knowledge of the specific rule, not reasoning.** Most misses come from a missing mechanism: the
   method of an ordinance article, a Rz, an exception, the right article. Reasoning, misreading and calculation
   together account for under 10%. Opus has the same pattern on a much smaller loss.
2. **Haiku leaves web search mostly unused.** On 34 of the 96 rule misses it did not search at all. It averaged 1.4
   calls on the misses and 0.8 on items with full points. It does not notice what it does not know, so retrieval
   should be triggered by the question, not left to the model's choice.
3. **Superseded law.** At least 7 misses (about 14 points) apply law that has been replaced: the IV four-step scale
   before 2022, the one-year ATSG limitation before 2021, Art. 14a ELV before 2021, an old IVG article. Most figure
   misses use 2023/24 amounts. Retrieval has to be by date.
4. **Little room for logic in its own right.** Calculation and application errors are rare. The one large calculation
   task (AHV pension, 12 points) would need a tested calculator, not reasoning checks. Formal rules pay where they
   carry knowledge (methods, exceptions, figures) more than where they check reasoning.
5. **Grader and solution account for about 6% of lost points** (10.6 of 172.4), less than the grader's run-to-run noise.

## Law search (phase 3, development set)

`law_search.py` measures the law search alone: are the articles cited in the official solutions of the German
development items (2017-2024) among the retrieved passages? Search plans (Haiku) are cached in `law_search/plans.jsonl`;
tables in `law_search/results.md`, per item in `law_search/items.jsonl`.

## Dense, hybrid and reranked search (phase 5, development set)

Same recall set as the law search (502 cited articles in 428 items). `dense_search.py`: BM25, dense and hybrid search
(`dense_search/results.md`; `others.md` shows the non-Fedlex passages of 15 items for a check by hand).
`rerank_search.py`: the hybrid's top 50 reranked by local cross-encoders (too slow on this CPU, dropped) or listwise by
Haiku and Qwen3-235B (`rerank_search/results.md`, replies in `llm_<model>.jsonl`; the candidates are rebuilt with
`candidates`, not versioned).
