# Lost points by cause (phase 6 step 6)

`opus-dense-rag`, runs opus on the 2024 development items + 2023 BV (51 items below full points in a run, 51 item-runs). Points are exam-weighted, mean of the 1 runs: 55.6 of 679.0 lost (8.2%). Causes: Haiku first pass (claudecode/haiku), 27 item-runs checked by hand (hand cause wins; agreement with Haiku 18 of 27).

| Cause | Item-runs | Points lost | Share of lost | Share of all points |
|---|---|---|---|---|
| search | 12 | 11.7 | 21% | 1.7% |
| answer | 19 | 19.0 | 34% | 2.8% |
| figure | 3 | 3.5 | 6% | 0.5% |
| material | 3 | 7.9 | 14% | 1.2% |
| grader | 8 | 5.3 | 10% | 0.8% |
| bug | 6 | 8.1 | 15% | 1.2% |

Points lost by subject and cause:

| Subject | search | answer | figure | material | grader | bug | all |
|---|---|---|---|---|---|---|---|
| soziale_sicherheit | 1.0 | 3.5 | 0.0 | 5.0 | 1.7 | 0.0 | 11.2 |
| bv | 0.0 | 0.4 | 0.0 | 0.0 | 1.1 | 8.1 | 9.7 |
| uv | 0.2 | 8.2 | 0.0 | 0.0 | 1.0 | 0.0 | 9.5 |
| eo_fz | 2.0 | 0.0 | 2.0 | 2.0 | 0.0 | 0.0 | 6.0 |
| iv | 4.0 | 0.9 | 1.0 | 0.0 | 0.0 | 0.0 | 5.9 |
| alv | 0.0 | 4.5 | 0.0 | 0.0 | 0.5 | 0.0 | 5.0 |
| ahv | 2.0 | 0.5 | 0.5 | 1.0 | 0.0 | 0.0 | 4.0 |
| el | 0.5 | 1.0 | 0.0 | 0.0 | 1.0 | 0.0 | 2.5 |
| mv | 2.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 2.0 |

Points lost by question kind and cause:

| Kind | search | answer | figure | material | grader | bug | all |
|---|---|---|---|---|---|---|---|
| open | 7.7 | 14.1 | 3.5 | 7.9 | 3.8 | 3.3 | 40.3 |
| table | 0.0 | 0.4 | 0.0 | 0.0 | 0.0 | 4.9 | 5.3 |
| true_false | 0.5 | 3.0 | 0.0 | 0.0 | 1.5 | 0.0 | 5.0 |
| matching | 2.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 2.0 |
| single_choice | 0.0 | 1.5 | 0.0 | 0.0 | 0.0 | 0.0 | 1.5 |
| fill_in | 1.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 1.0 |
| multiple_choice | 0.5 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.5 |

Cited articles (script check, no model): of the item-runs whose solution cites an article with its act (6), 3 had all cited articles among the passages, 3 at least one, 3 none. Cause by that:

| Cited articles in prompt | search | answer | figure | material | grader | bug |
|---|---|---|---|---|---|---|
| all (3) | 0 | 2 | 0 | 0 | 0 | 1 |
| some (0) | 0 | 0 | 0 | 0 | 0 | 0 |
| none (3) | 2 | 0 | 0 | 1 | 0 | 0 |
| solution cites none (45) | 10 | 17 | 3 | 2 | 8 | 5 |
