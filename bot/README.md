# SSI RAG bot

The chatbot. A **system** is one YAML file in `configs/`: the model, the system prompt and the steps it runs.
The benchmark (`-T system=<name>`) and the command line (`ask.py`) both call the same `pipeline.answer()`, so every
measured variant can be run again and compared.

```
bot/
  pipeline.py           Question, answer(question, config) -> state (output + trace), load_config
  steps.py              pipeline steps (past_exams, generate, logic_check), registered in STEPS
  prompts.py            system prompts by name (exam)
  corpus/passages.py    RAG corpus (phase 3): Fedlex articles, BSV/OAK Rz, leaflet sections as passages with
                        reference and validity -> index/passages/<source>.jsonl; `show <source> <ref>` to inspect
  sources/              retrieval sources used by steps
    past_exams.py       FEAS 2017-2024 tasks with official solutions (BM25, from collectors/feas_past.py)
    law.py              the law corpus as SQLite FTS5 (index/law.sqlite): build, search (BM25, date filter),
                        article / Rz lookup valid at a date
    law_query.py        search for one question: model-written terms and articles + BM25, merged (RRF);
                        `<item id>` tries it on a development item
    graph.py            structure graph (phase 4): articles and Rz as nodes, citation and next-article edges with
                        validity -> index/graph.sqlite; entry by named articles and heading search, personalized PageRank
    concept_*.py        concept graph (phase 4, HippoRAG 2): triples, Qwen3 embeddings (Nebius), graph, query step
    dense.py            dense index (phase 5): all German passages embedded (index/dense/de/), cosine search valid at a
                        date; hybrid search (BM25 lists of law_query + dense list, RRF)
    rerank.py           listwise reranking by a model (phase 5): prompt and reply parsing
  claude_code_model.py  Inspect model provider claudecode/<model>: Claude Code on the subscription; records every
                        call (transcript), stops an answer at once when its tool server fails, repeats a call that ends
                        without a result
  mcp_relay.py          local relay to a remote MCP server: only the named tools, plain-text results
  logic/                symbolic layer: rules as Z3 constraints that check a draft
    engine.py           terms, rules, solve(): queries, claims, general statements (domain independent)
    check.py            the logic_check step: map the question and draft onto terms, check them, revise on a finding
    report.py           one readable report per question, from a run log
    trial.py            tries a system on past papers (development data, no grader)
    test_engine.py      engine tests, no model calls
    el/                 the EL domain: figures, terms, rules, tests on past papers (el/README.md); reports in runs/, trials/
  configs/<name>.yaml   systems (frozen once a run has used them)
  ask.py                command line: uv run bot/ask.py <system> "<question>" [--lang --as-of --subject]
```

## Systems

| Config | What it is |
|---|---|
| `haiku-memory` | Haiku 5.5, exam prompt, one call, no tools (reference) |
| `haiku-web` | Haiku 5.5 with Claude Code's own web search and fetch, exam sites blocked (reference to beat) |
| `haiku-law-rag` | Haiku 5.5, 20 Fedlex articles + 5 other passages from BM25 search (step `law_rag`) before the question |
| `haiku-graph-struct` | Haiku 5.5, the same budget chosen from the structure graph (step `graph_rag`), no passage search |
| `haiku-graph-concept` | Haiku 5.5, 20 Fedlex articles chosen from the concept graph (step `concept_rag`, HippoRAG 2; question embedded via Nebius), no other passages |
| `haiku-dense-rag` | Haiku 5.5, the 20 Fedlex articles + 5 other passages nearest to the question embedding (step `dense_rag`), no model call before the answer |
| `haiku-hybrid-rag` | Haiku 5.5, the same budget from BM25 (with the Haiku plan of `law_rag`) and the dense search, RRF with dense weighted 2 (step `hybrid_rag`) |
| `haiku-hybrid-rerank` | as `haiku-hybrid-rag`, but the top 50 Fedlex articles reranked by one more Haiku call, first 20 kept (step `hybrid_rerank`) |
| `haiku-el-z3` | Haiku 5.5, then the EL rules in Z3 check the draft (`bot/logic/`, step `logic_check`); revised only on a finding |
| `sonnet-memory` | Sonnet 5.5, no tools |
| `opus-memory` | Opus 5.5, no tools |
| `opus-past-exams` | Opus + the 5 best-matching earlier exam tasks with official solutions before the question |
| `opus-opencaselaw-mcp` | Opus + the opencaselaw MCP server (all tools; Opus decides when to call) |
| `opus-cite-check` | Opus + opencaselaw lookups and a prompt rule to look up every cited article |

The runs of 2026-10-23 and 2026-10-30 were made before this package existed; their prompts were rebuilt by the bot
and are identical (100 of 100 per run), so their logs carry the system tags. Results per system:
`benchmark/RESULTS.md`, section "Systems (progression)".

## Rules

- A config is frozen once a benchmark run has used it (the run stores its text and sha256; `tag_logs.py` warns if the
  file changed). Change a system by copying it to `<name>-v2.yaml`.
- The same holds for what a used step or prompt does: add a parameter whose default keeps the old behaviour, or a
  new step / prompt name.
- A step is `async def step(state, **params)`: it adds to `state.messages`, sets `state.output` or both, and appends
  one record to `state.trace` (in the benchmark: sample metadata `bot_trace`).
- `haiku-el-z3` broke this rule: its step and prompt changed after its first run (see `STATUS.md`).
- New system: write the config, try it on a few items (`--limit 5`), then run it on the German items and compare it with
  `haiku-memory` and `haiku-web`.
