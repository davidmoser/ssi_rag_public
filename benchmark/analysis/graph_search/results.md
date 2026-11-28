# Structure-graph search on the development set (433 German items 2017-2024 citing an article)

Gold: 502 cited articles in the corpus at the item's year, in 428 items. Plans: claudecode/haiku, low effort (433 cached). Defaults: {'alpha': 0.5, 'rev': 1.0, 'hub': 0.0, 'w_label': 0.5, 'w_next': 0.0, 'k_labels': 10}. Baseline (BM25, law_search): fedlex+near@20 73%.

| Variant | Articles found | Recall | Items with all found |
|---|---|---|---|
| named | 197 | 39% | 150 of 428 (35%) |
| labels | 190 | 38% | 160 of 428 (37%) |
| entry | 304 | 61% | 250 of 428 (58%) |
| graph@15 | 292 | 58% | 240 of 428 (56%) |
| graph@20 | 302 | 60% | 249 of 428 (58%) |
| graph@30 | 323 | 64% | 268 of 428 (63%) |
| grid alpha=0.3 | 302 | 60% | 249 of 428 (58%) |
| grid alpha=0.7 | 303 | 60% | 251 of 428 (59%) |
| grid alpha=0.85 | 298 | 59% | 246 of 428 (57%) |
| grid rev=0.5 | 299 | 60% | 247 of 428 (58%) |
| grid rev=2.0 | 301 | 60% | 249 of 428 (58%) |
| grid hub=0.3 | 303 | 60% | 250 of 428 (58%) |
| grid hub=0.6 | 299 | 60% | 246 of 428 (57%) |
| grid w_label=0.25 | 301 | 60% | 249 of 428 (58%) |
| grid w_label=1.0 | 298 | 59% | 245 of 428 (57%) |
| grid w_label=0.0 | 271 | 54% | 220 of 428 (51%) |
| grid w_next=0.5 | 314 | 63% | 259 of 428 (61%) |
| grid w_next=1.0 | 315 | 63% | 259 of 428 (61%) |
| grid w_next=2.0 | 316 | 63% | 259 of 428 (61%) |
| grid alpha=0.7, w_next=1.0 | 321 | 64% | 264 of 428 (62%) |
| grid hub=0.3, w_next=1.0 | 305 | 61% | 252 of 428 (59%) |
| grid alpha=0.7, w_next=1.0, k_labels=5 | 319 | 64% | 261 of 428 (61%) |
| grid alpha=0.7, w_next=1.0, k_labels=3 | 313 | 62% | 253 of 428 (59%) |
| grid alpha=0.85, w_next=1.0, k_labels=5 | 315 | 63% | 257 of 428 (60%) |
| grid alpha=0.7, w_label=0.25, w_next=1.0, k_labels=5 | 321 | 64% | 261 of 428 (61%) |

Gold articles missed by graph@20, distance from the seeds over the year's citation edges:

1 hop 91, further / none 52, 2 hops 46, seed (ranked out) 11
