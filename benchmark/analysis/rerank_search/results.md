# Reranking the hybrid search (428 development items citing an article)

Gold: 502 cited articles. Candidates: the hybrid search's top 50 Fedlex articles (haiku-hybrid-rag's search); rerankers on the CPU, passages cut at 2000 characters, 1024 tokens per pair. hybrid@50 = all candidates (the ceiling).

| Variant | Articles found | Recall | Items with all found |
|---|---|---|---|
| hybrid@10 | 388 | 77.3% | 324 of 428 (76%) |
| hybrid@20 | 431 | 85.9% | 362 of 428 (85%) |
| hybrid@30 | 441 | 87.8% | 371 of 428 (87%) |
| hybrid@50 | 456 | 90.8% | 385 of 428 (90%) |
| haiku@10 | 441 | 87.8% | 371 of 428 (87%) |
| haiku@20 | 453 | 90.2% | 382 of 428 (89%) |
| haiku@30 | 455 | 90.6% | 384 of 428 (90%) |
| haiku+rrf@10 | 428 | 85.3% | 359 of 428 (84%) |
| haiku+rrf@20 | 450 | 89.6% | 380 of 428 (89%) |
| haiku+rrf@30 | 456 | 90.8% | 385 of 428 (90%) |
| qwen235@10 | 419 | 83.5% | 354 of 428 (83%) |
| qwen235@20 | 437 | 87.1% | 370 of 428 (86%) |
| qwen235@30 | 448 | 89.2% | 378 of 428 (88%) |
| qwen235+rrf@10 | 425 | 84.7% | 358 of 428 (84%) |
| qwen235+rrf@20 | 446 | 88.8% | 376 of 428 (88%) |
| qwen235+rrf@30 | 453 | 90.2% | 383 of 428 (89%) |
