# Lost points by cause (phase 6 step 3)

`haiku-dense-rag`, runs run1, run2 on the 2024 development items + 2023 BV (98 items below full points in a run, 166 item-runs). Points are exam-weighted, mean of the 2 runs: 115.6 of 679.0 lost (17.0%). Causes: Haiku first pass (claudecode/haiku), 71 item-runs checked by hand (hand cause wins; agreement with Haiku 41 of 71).

| Cause | Item-runs | Points lost | Share of lost | Share of all points |
|---|---|---|---|---|
| search | 40 | 31.9 | 28% | 4.7% |
| answer | 83 | 57.4 | 50% | 8.5% |
| figure | 7 | 4.5 | 4% | 0.7% |
| material | 5 | 7.5 | 6% | 1.1% |
| grader | 17 | 6.6 | 6% | 1.0% |
| bug | 14 | 7.7 | 7% | 1.1% |

Points lost by subject and cause:

| Subject | search | answer | figure | material | grader | bug | all |
|---|---|---|---|---|---|---|---|
| bv | 0.0 | 9.9 | 0.0 | 0.0 | 0.0 | 7.7 | 17.6 |
| ahv | 10.1 | 5.0 | 0.0 | 1.0 | 0.0 | 0.0 | 16.1 |
| soziale_sicherheit | 1.0 | 6.4 | 0.0 | 5.5 | 2.2 | 0.0 | 15.1 |
| uv | 3.5 | 8.1 | 0.0 | 0.0 | 3.0 | 0.0 | 14.5 |
| alv | 2.5 | 8.5 | 2.0 | 0.0 | 0.5 | 0.0 | 13.5 |
| iv | 2.5 | 5.3 | 2.5 | 0.0 | 0.4 | 0.0 | 10.6 |
| el | 2.3 | 4.6 | 0.0 | 0.0 | 0.0 | 0.0 | 6.8 |
| eo_fz | 2.0 | 3.5 | 0.0 | 1.0 | 0.2 | 0.0 | 6.7 |
| mv | 2.0 | 4.5 | 0.0 | 0.0 | 0.0 | 0.0 | 6.5 |
| koordination | 3.5 | 1.8 | 0.0 | 0.0 | 0.2 | 0.0 | 5.5 |
| recht | 2.5 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 2.5 |

Points lost by question kind and cause:

| Kind | search | answer | figure | material | grader | bug | all |
|---|---|---|---|---|---|---|---|
| open | 27.7 | 38.0 | 3.0 | 6.5 | 4.8 | 3.6 | 83.6 |
| table | 0.8 | 9.9 | 0.0 | 0.0 | 0.0 | 4.1 | 14.8 |
| true_false | 2.0 | 3.8 | 0.0 | 0.0 | 1.2 | 0.0 | 7.0 |
| single_choice | 1.0 | 4.0 | 1.5 | 0.0 | 0.0 | 0.0 | 6.5 |
| fill_in | 0.0 | 1.0 | 0.0 | 1.0 | 0.0 | 0.0 | 2.0 |
| multiple_choice | 0.5 | 0.2 | 0.0 | 0.0 | 0.5 | 0.0 | 1.2 |
| matching | 0.0 | 0.5 | 0.0 | 0.0 | 0.0 | 0.0 | 0.5 |

Cited articles (script check, no model): of the item-runs whose solution cites an article with its act (28), 17 had all cited articles among the passages, 18 at least one, 10 none. Cause by that:

| Cited articles in prompt | search | answer | figure | material | grader | bug |
|---|---|---|---|---|---|---|
| all (17) | 0 | 12 | 0 | 0 | 1 | 4 |
| some (1) | 0 | 1 | 0 | 0 | 0 | 0 |
| none (10) | 5 | 3 | 0 | 2 | 0 | 0 |
| solution cites none (138) | 35 | 67 | 7 | 3 | 16 | 10 |
