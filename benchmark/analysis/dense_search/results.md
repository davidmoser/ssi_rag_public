# Phase 5 searches on the development set (433 German items 2017-2024 citing an article)

Gold: 502 cited articles in the corpus at the item's year, in 428 items. Fedlex passages only; BM25 plans: Haiku, low effort (law_search/plans.jsonl); dense: Qwen3-Embedding-8B over all German passages; RRF lists 30 deep.

| Variant | Articles found | Recall | Items with all found |
|---|---|---|---|
| bm25-question@10 | 188 | 37.5% | 162 of 428 (38%) |
| bm25-question@20 | 220 | 43.8% | 191 of 428 (45%) |
| bm25-question@30 | 229 | 45.6% | 198 of 428 (46%) |
| bm25@10 | 321 | 63.9% | 264 of 428 (62%) |
| bm25@20 | 368 | 73.3% | 306 of 428 (71%) |
| bm25@30 | 383 | 76.3% | 318 of 428 (74%) |
| dense@10 | 381 | 75.9% | 323 of 428 (75%) |
| dense@20 | 420 | 83.7% | 353 of 428 (82%) |
| dense@30 | 435 | 86.7% | 366 of 428 (86%) |
| hybrid@10 | 369 | 73.5% | 306 of 428 (71%) |
| hybrid@20 | 421 | 83.9% | 352 of 428 (82%) |
| hybrid@30 | 440 | 87.6% | 370 of 428 (86%) |
| hybrid-dense2@10 | 388 | 77.3% | 324 of 428 (76%) |
| hybrid-dense2@20 | 431 | 85.9% | 362 of 428 (85%) |
| hybrid-dense2@30 | 441 | 87.8% | 371 of 428 (87%) |
| hybrid-dense3@10 | 395 | 78.7% | 329 of 428 (77%) |
| hybrid-dense3@20 | 432 | 86.1% | 363 of 428 (85%) |
| hybrid-dense3@30 | 439 | 87.5% | 370 of 428 (86%) |
| hybrid-noplan@10 | 355 | 70.7% | 300 of 428 (70%) |
| hybrid-noplan@20 | 403 | 80.3% | 341 of 428 (80%) |
| hybrid-noplan@30 | 420 | 83.7% | 355 of 428 (83%) |

At 20: found by bm25 only 23, by dense only 75, by either 443 (88.2%; the ceiling of a perfect merge of the two top-20 lists).
