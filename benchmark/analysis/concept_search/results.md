# Concept-graph search on the development set (433 German items 2017-2024 citing an article)

Gold: 502 cited articles in the corpus at the item's year, in 428 items; 13 of them in OR/ZGB, which the graph leaves out (counted as missed). Triple filter: claudecode/haiku, low effort, top 5 candidates; triples kept per item: 0: 26, 1: 61, 2: 118, 3: 108, 4: 66, 5: 49 (no triple kept: passage similarity alone, 26 items). Baselines at 20 articles: BM25 (law_search fedlex+near@20) 73%, structure graph (graph_search graph@20) 64%.

| Variant | Articles found | Recall | Items with all found |
|---|---|---|---|
| dense@20 | 409 | 81% | 349 of 428 (82%) |
| dense@30 | 424 | 84% | 362 of 428 (85%) |
| entry@20 | 119 | 24% | 104 of 428 (24%) |
| graph-nosyn@20 | 397 | 79% | 339 of 428 (79%) |
| graph-nosyn@30 | 420 | 84% | 359 of 428 (84%) |
| graph syn 0.80@20 | 405 | 81% | 346 of 428 (81%) |
| graph syn 0.80@30 | 425 | 85% | 363 of 428 (85%) |
| graph syn 0.85@20 | 402 | 80% | 343 of 428 (80%) |
| graph syn 0.85@30 | 424 | 84% | 362 of 428 (85%) |
| graph syn 0.90@20 | 402 | 80% | 342 of 428 (80%) |
| graph syn 0.90@30 | 423 | 84% | 362 of 428 (85%) |
| graph syn_abbr 0.80@20 | 406 | 81% | 347 of 428 (81%) |
| graph syn_abbr 0.80@30 | 425 | 85% | 363 of 428 (85%) |
| graph syn_abbr 0.85@20 | 402 | 80% | 343 of 428 (80%) |
| graph syn_abbr 0.85@30 | 424 | 84% | 362 of 428 (85%) |
| graph syn_abbr 0.90@20 | 401 | 80% | 341 of 428 (80%) |
| graph syn_abbr 0.90@30 | 422 | 84% | 361 of 428 (84%) |
