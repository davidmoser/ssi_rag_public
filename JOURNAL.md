# SSI RAG – Journal

The main steps and what they taught us, a few sentences each. Added to when a major phase ends.
Scores: share of exam points; grades: Swiss 1–6 scale (4 = pass), mean over de/fr/it. Unless noted, runs use the
same 100-question sample, which gives noisy grades (± about 2–3 points on the score).

## Phase 1: benchmark and first measurements (2026-10-15 to 11-02)

**Benchmark built.** 1,293 questions with official solutions from the FEAS Berufsprüfung 2025 (all subjects except
health insurance, de/fr/it), graded by Haiku 5.5 against the solution. v1 put fill-in texts and earlier exam context
into the questions (101 items had been unanswerable); v2 weights each question by its exam points, so runs report the
share of exam points and an exam grade per part.

**Grader settled.** Haiku 5.5, hand-checked on 23 answers: 17 agree, 6 too strict, none too generous. The prompt was
then changed to give credit for follow-on errors; runs before 2026-10-28 are indications only.

**Models from memory and with web search** (API, old grader prompt, v1): Haiku 58.9% (grade 4.0), Sonnet 70.8% (4.6);
with web search Haiku 68.5% (4.6), Sonnet 76.2% (5.0). Haiku with web on all 1,293 questions: 68.4% (4.3). Web search
added 5–10 points; the model matters more than anything we added.

**Through Claude Code on the subscription** (v2, new grader prompt): Opus from memory 89.5% (5.5), Sonnet from
memory 78.3% (5.0). Opus already passes comfortably from memory.

**Help for Opus:** opencaselaw MCP (case law, statutes) 88.8% (5.5), used on only 15 of 100 questions; five
similar past-exam passages in the prompt 91.8% (5.7); looking up every cited article 90.8% (5.6), with 88% of
citations checked. None is clearly above Opus from memory (differences ±2, within noise).

**Lesson.** So far we only added material around the model and left every decision to it, so the gains were small
and we cannot say why the system is good. The bot also performs roughly the same across the languages, so further work
concentrates on German for the moment.

## Phase 2: hard logic with Z3, EL only (2026-11-05 to 11-07)

**Built.** `haiku-el-z3`: Haiku drafts an answer from memory and maps question and draft onto a fixed vocabulary; Z3
checks that against the EL rules and names the articles; Haiku revises once if Z3 disagrees. The rules (199 terms, 199
rules from ELG, ELV, ATSG and WEL, with yearly figures) were written by an agent that did not see the 2025 exam. With
facts entered by hand they pass 221.5 of 240 points on the 2021–2024 papers.

**First run.** 87 EL items of the 2025 paper (de/fr/it): 60.0%, against Haiku from memory 51.3% and with web 59.1%, at
about 15% of the output tokens of a full Haiku run. On closed questions 7 drafts were fixed and none broken; 7 wrong
drafts drew no finding.

**Changes.** Calculations stayed open because of missing facts, so amounts not mentioned now count as zero (reported as
assumptions). Claims could only be `term op value`, so a general rule could not be tested: on 1-a, Z3 assumed zero costs
and agreed with a wrong draft although the right rule was there. Z3 can now test "if ... then ..." and "some case ..."
statements by searching for a counterexample. Haiku at first used them on 17 of 29 questions, often leaving out
conditions, which produced false findings; a tighter prompt brought that down to 5.

**Problems with questions.** Mapping is the weak link and varies between runs. The zero assumption can contradict a right
value (6.2-b). One rule is wrong (children's living needs, 2.5). Haiku sometimes ignores a correct finding (1-b). ÜLG (task
3) is not covered, and some points have no vocabulary (1-e) or need date comparisons not yet supported (2.3).

**German items only, three runs, same grader:** before general statements 57.5% (closed 11 of 15), with them 58.3% (12),
with the tighter prompt 65.1% (12). On the same German items Haiku from memory has 46.8% and with web 64.9%, so the system
is well above memory but only level with web search. One run each, and both changes were made after looking at the 2025
paper, so this is no clean measure. The changes were also made under the same system name, against our rule that a used
system stays frozen, so its logs differ in code and must not be averaged.

**Lesson.** Z3 brought Haiku from memory up to the level of Haiku with web search, and adds auditability,
since we can see why an answer changed and on which articles. This is only a signal on a small subset of questions. Open:
whether this scales to all domains, and how Haiku's draft and Z3's check should work together, which needs more iteration.
The check relies on Haiku guessing the initial answer. We want to move towards a system where the language model
does the reasoning and a reliable, deterministic system provides the knowledge and all the references.

**Miss analysis (2026-11-10).** To choose the next direction we sorted every miss of `haiku-web` on the
German items (and of Opus on its sample) by cause, using five Opus agents; the labels were not checked by hand. 79% of
the lost points came from not knowing the specific rule (article, directive Rz, calculation method); wrong figures, left-out
parts and grader faults took about 5% each, and misreading or misapplying a rule only 4%. On a third of these misses Haiku
did not search at all, and several applied superseded law. Opus showed the same pattern on a much smaller loss. So the
model mostly lacks knowledge, not reasoning: phase 3 builds a search over our own law corpus that runs on every question
and returns the version in force at the question's date, and the logic idea is parked.

## Phase 3: a search over our own law corpus (2026-11-10 to 11-11)

**Corpus.** `bot/corpus/passages.py` cuts the collected sources into about 478k passages (164k German): Fedlex
one per article or annex, in every historical version; BSV directives one per margin number (Rz) or page; OAK BV
publications; AHV/IV leaflets one per section. Each passage has its reference ("Art. 28 IVG", "Rz 2511.02 WEL"), its
language and its validity window, so the search can return the law in force in a given year. 15 acts were added
(AVIG, EOG, FamZG, KVG and others).

**Index.** `bot/sources/law.py` puts them into one SQLite file (`index/law.sqlite`, 1 GB, built in 40 s): one
table of passages plus an FTS5 full-text index (an inverted index: word → passages, ranked by BM25) per language.
Articles and Rz are also looked up exactly by number. A search takes about 0.01 s.

**Search per question.** `bot/sources/law_query.py`: one cheap Haiku call (low effort) writes the legal terms the
rule is likely phrased in and the articles it probably sits in. Three ranked lists, BM25 on the question, BM25 on
the terms and the named articles with their neighbours, merged by reciprocal rank fusion, only passages valid in the
exam year. Measured on 433 German development items against the articles cited in the official solutions: the
question's own words find 31%, the merged search 63% at 15 passages, Fedlex only with neighbours 73% at 20. Weakest
is MVG (37 of 104 cited articles missed). The misses are mostly a neighbouring or parallel article.

**Bot.** `haiku-law-rag`: the search runs on every question and puts 20 Fedlex articles and 5 directive, OAK or
leaflet passages (about 32k characters) before the question; Haiku answers in one call. Development set (100
German items, one run each): 82.0 against Haiku from memory 71.5. Test set (2025, 433 German items, two runs, about
33 minutes each): 83.7 and 84.5, mean 84.1. Paired on the same items, that is +9.5 ± 1.9 points over Haiku with web
search (74.6; 104 items better, 47 worse) and +18.7 ± 2.2 over Haiku from memory (65.4). A clean measure: search and
system were built on development items only. Weak spots: Soziale Sicherheit 76 (web 83), MV 69, EO/FZ 74.

**Lesson.** The miss analysis was right: Haiku lacked the specific rules, not the reasoning. Giving it the right
articles in the version in force brought the first clear gain over web search, with a plain word search and no
embeddings. A quarter of the cited articles are still not found, so the next step separates search misses from
answer misses on development items.

## Phase 4: graph RAG over the law corpus (2026-11-12 to 11-18)

**Aim.** Two graph bots over the same corpus as `haiku-law-rag`, each with its own retrieval and the same answer step:
a structure graph parsed from the law and a concept graph extracted by a model. Both were measured first on the recall
set (433 German development items: how many of the 502 articles cited in the official solutions are among the 20
articles a search returns), then on the German test set (433 items, 2 runs each).

**Structure graph** (`haiku-graph-struct`, `bot/sources/graph.py`). 37.6k nodes (Fedlex articles, directive Rz,
leaflet sections), 41k *cites* edges with their validity and 10k *next article* edges. One Haiku call names likely
articles and heading keywords; they seed a personalized PageRank that picks 20 Fedlex articles and 5 other passages.
Recall 64% (BM25 search 73%). 90% of the citations stay within one act, so PageRank barely got beyond its seeds; only
the next-article edges helped (+4 points of recall). Test set 82.2, 1.9 ± 1.4 below `haiku-law-rag`.

**Concept graph** (`haiku-graph-concept`, `bot/sources/concept_*.py`), built as in HippoRAG 2 (2025). Haiku read the
16.0k German Fedlex passages valid since 2017 (OR and ZGB left out, identical versions merged) and wrote 165k open
triples (subject, relation, object) with 115k distinct phrases, in 2.3 hours and about 10% of the weekly limit.
Passages, triples and phrases were embedded with Qwen3-Embedding-8B via Nebius (11.3M tokens, about $0.12). Graph:
phrase and passage nodes, relation edges, passage–phrase edges and synonym edges between phrases with close
embeddings. At query time the question is matched to the 5 nearest triples, Haiku keeps the fitting ones, their
phrases and (weakly) the question's nearest passages seed a personalized PageRank, and the 20 best Fedlex articles
go to the answer step (no directives: the graph has none).

**Synonyms.** Qwen3 embeds short phrases by their spelling more than their meaning: IV-Rente was closer to Altersrente
(0.85) than to Invalidenrente (0.81). Writing the abbreviations out before embedding fixed that (0.88 vs 0.77). At the
paper's threshold of 0.8 synonym edges outnumber relation edges ten to one, as in the paper's own graphs. On the
recall set none of this mattered: thresholds 0.80/0.85/0.90, with and without abbreviations written out, all gave
80–81%, without synonym edges 79%.

**Recall.** The surprise of the phase: the plain embedding search over the same passages finds 81% of the cited
articles, against 73% for the BM25 search of phase 3, and the graph adds nothing to it (best variant 4 articles more,
7 fewer). The passages of the kept triples alone find 24%. The passage seeds carry far more weight than the phrase
seeds, as in HippoRAG 2's defaults, so the walk mostly reorders the embedding ranking. Embedding and BM25 search
complement each other: together they find 88%.

**Test set** (2025, 433 German items, share of exam points, mean of 2 runs; paired differences ± standard error):

| Haiku 5.5 | Score | vs `haiku-graph-concept` |
|---|---|---|
| from memory (`haiku-memory`, 1 run) | 65.4 | -19.0 ± 2.1 |
| with web search (`haiku-web`, 1 run) | 74.6 | -9.7 ± 1.8 |
| BM25 law RAG (`haiku-law-rag`, phase 3) | 84.1 | -0.3 ± 1.6 |
| structure graph (`haiku-graph-struct`) | 82.2 | -2.1 ± 1.6 |
| concept graph (`haiku-graph-concept`; 84.5, 84.2) | 84.4 | – |

The concept graph is level with BM25 RAG although it gets only 20 Fedlex articles and no directives, and the structure
graph is slightly below both. By subject (concept / BM25 RAG / structure graph) the concept graph is weak on AHV
(71 / 84 / 72), whose practice sits largely in the directives, and strong on MV (81 / 69 / 73) and EO/FZ (80 / 74 / 71).
A clean measure: graphs, query steps and settings were built and chosen on development items; the test set ran once
per system at the end. Usage of the two test runs: about 25% of a 5-hour window and 3% of the week (including two
runs stopped by a Nebius network error and finished with `eval-retry`).

**Not done, could help.**
- Combine BM25 and embedding search (88% together on the recall set), then a reranker; a plain embedding RAG bot as
  its own reference.
- The concept graph's settings are HippoRAG 2's defaults, untuned: a lower passage-seed weight or more candidate triples
  would give the graph itself more say.
- Directives (57k passages), OR and ZGB in the concept graph; AHV suggests the directives matter most.
- Triple quality: long one-off objects, hub subjects (Bundesrat, Versicherte), relations leaking into objects; no
  normalisation of plural and case.
- The questions the graphs are made for were not measured: multi-hop, overview and comparison questions (the hand
  check of a few open questions planned for this phase was not done). The recall set mostly asks for one cited
  article, where HippoRAG 2 also reports little gain over embedding search.
- Split search misses from answer misses on development items (open since phase 3); act-level links ("ATSG applies")
  and cross-act links in the structure graph; the model walking the graph itself (agentic).

**Lesson.** Neither graph helped on exam items: the structure graph cannot get far from its entry articles, and the
concept graph's walk is dominated by its embedding seeds. What did help was semantic search: Qwen3 embeddings find
the cited articles more often than BM25 with a model-written search plan, and the bot built on them matches BM25 RAG
with fewer passages. The next gain is more likely from combining the two searches and adding the directives than from
graph structure. The concept graph itself (triples, embeddings, graph) is built and kept for questions that need
links across articles.

Two practical lessons: many parallel `claude -p` processes filled the home router's connection table (11 connections
each; 2 with `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`), and a single network error in a step stops a whole Inspect
run, so every outside call in a bot step needs retries.

## Phase 5: plain RAG – dense, BM25, hybrid, reranked (2026-11-18 to 11-19)

**Aim.** The most common RAG, which should have come first: embed the passages, put the question's nearest before it.
Compared with the BM25 bot of phase 3 and a combination of both, then with a reranker, all with the same budget (20
Fedlex articles + 5 directive / OAK / leaflet passages, valid in the exam year) and the same answer step.

**Dense index** (`bot/sources/dense.py`). All 160k German passages of the corpus (Fedlex all acts and versions, BSV
directives, OAK, leaflets; tables of contents left out), 146k distinct texts, embedded with Qwen3-Embedding-8B via
Nebius in 17 minutes (60M tokens, about $0.60). Search is brute force in memory, about 2 s per question.

**Recall** (433 German development items, 502 articles cited in the official solutions, Fedlex articles at 20):

| Search | Recall @20 |
|---|---|
| BM25 on the question alone, no model call | 43.8% |
| BM25 with the Haiku search plan (`haiku-law-rag`) | 73.3% |
| dense (question embedding only) | 83.7% |
| hybrid: BM25 lists + dense list, RRF, dense weighted 2 | 85.9% |
| hybrid top 50, reranked by Haiku (listwise, one call) | 90.2% |
| hybrid top 50, reranked by Qwen3-235B (Nebius) | 87.1% |
| all 50 hybrid candidates (ceiling of reranking) | 90.8% |

BM25 needs the Haiku plan; without it, it is far below dense. The two searches complement each other (the union of both
top-20 lists holds 88%), but a merged list has only 20 slots: with equal RRF weights the four BM25 lists outvote the one
dense list and push out as many dense hits as they add, so the dense list had to be weighted 2. Local cross-encoders
(bge-reranker-v2-m3, Qwen3-Reranker-0.6B) took about 5 minutes per item on this CPU and were dropped; Nebius serves no
reranker. The official solutions never cite a directive, so the directive passages have no recall figure.

**Test set** (2025, 433 German items, share of exam points, mean of 2 runs; paired differences ± standard error):

| Haiku 5.5 | Score | vs `haiku-hybrid-rerank` | Haiku tokens per run |
|---|---|---|---|
| with web search (`haiku-web`, 1 run) | 74.6 | -12.2 ± 1.7 | |
| BM25 RAG (`haiku-law-rag`, phase 3) | 84.1 | -2.8 ± 1.2 | |
| concept graph (`haiku-graph-concept`, phase 4) | 84.4 | -2.5 ± 1.2 | |
| dense RAG (`haiku-dense-rag`; 84.6, 86.0) | 85.3 | -1.6 ± 1.2 | 7.9M |
| hybrid RAG (`haiku-hybrid-rag`; 85.6, 86.9) | 86.2 | -0.7 ± 0.8 | 9.4M |
| hybrid + Haiku rerank (`haiku-hybrid-rerank`; 86.2, 87.6) | 86.9 | – | 16.2M |

Every step up in recall shows in the score, but by much less: +4.3 points of recall from reranking give +0.7 ± 0.8
points of score at 1.7 times the tokens, and the hybrid's extra Haiku call (the search plan, +18% tokens) gives +0.9 ±
1.1 over dense. Only the distance to BM25 RAG (+2.1 to +2.8) is clearly beyond the noise. Haiku fills gaps from its own
knowledge, so an article at rank 15 instead of 25 seldom changes an answer. By subject, dense search is weak on AHV
(72, BM25 RAG 84) although it has the directives, so phase 4's guess that AHV needs the directives was wrong; BM25's
strength there more likely comes from the articles and Rz the Haiku plan names. Dense is strong on EL (84 vs 75) and
MV (85 vs 69). A clean measure: search settings and the rerank prompt were chosen on development items. Usage: the
two rerank runs with their trials took about 45% of a 5-hour window and 6% of the week (meters read before and after);
the four dense and hybrid runs were not metered, by their tokens about half of that per run.

**Lesson.** The plain dense RAG, with no model call before the answer, is as good as everything we built before it;
better retrieval on top of it (hybrid, reranking) moves the recall clearly and the score only a little. With Haiku
at about 85–87% on the test set, the gains are now more likely in how the model uses the passages (reading, checking,
asking again) and in the items it gets wrong despite the right article than in finding the article.

## Phase 6: diagnosis and write-up (2026-11-19 to 11-26)

**Aim.** Find out where the remaining points go, run Opus on the test set and write the results up (`README.md`).
The diagnosis used development items only: the German 2024 series plus the 2023 BV paper, 394 items. Baseline
`haiku-dense-rag` (phase 5): 83.0, mean of 2 runs.

**Lost points by cause** (`benchmark/analysis/lost_points.py`). A Haiku classifier gave every answer below full
points one cause. For the write-up Claude checked one by one every answer it put down to the grader (71 Haiku and
27 Opus answers checked in all). Of Haiku's 42, 15 held up; 14 were the split-item points bug, which got its own cause,
and 9 were Haiku's own errors, where the classifier believed the answer's confident reasoning over the official
solution. Points lost of 100:

| Cause | Haiku | Opus |
|---|---|---|
| answer: rule in the passages, misread or misapplied | 8.5 | 2.8 |
| search: rule not in the passages, model did not know it | 4.7 | 1.7 |
| grader or solution wrong | 1.0 | 0.8 |
| benchmark bug: split-item points | 1.1 | 1.2 |
| material the bot cannot have (exam annex tables) | 1.1 | 1.2 |
| right method, wrong figure | 0.7 | 0.5 |
| all | 17.0 | 8.2 |

**Variants** (same 394 items, one run each, paired against the baseline): perfect retrieval, with the articles the
solution cites added, 82.5 (-0.5 ± 1.3); the dense search already had the cited article in 79 of 95 cases. Haiku from
the passages alone 73.0 (-10.0 ± 1.7); Opus from the passages alone loses only 3.8 against Opus with memory. Opus with
the same passages 91.8 (+8.8 ± 1.8): it halves the loss, fixes most misapplied rules and often knows what the search
missed (17 of the 24 items Haiku lost mainly to search fully right).

**Test set** (2025, 433 German items, one run each; API-equivalent price per 100 questions from the logged tokens,
grader and search fees left out):

| System | Score | vs `opus-dense-rag` | Price |
|---|---|---|---|
| Haiku with hybrid RAG and rerank (phase 5) | 86.9 | | $0.64 |
| Opus from memory (`opus-memory`) | 87.1 | -6.2 ± 1.4 | $3.2 |
| Opus with web search (`opus-web`) | 89.8 | -3.5 ± 1.1 | $3.5 |
| Opus with dense RAG (`opus-dense-rag`) | **93.3** | – | $10 |

Opus with dense RAG (exam grade 5.8) is the first system that clearly beats a strong model with web search. Haiku with
reranking matches Opus from memory at a fifth of its price. Usage: about 2 five-hour windows for Opus with dense RAG on
the test set, 1.6 windows and 22% of the week on the development items; runs stopped at the limits were finished with
`eval-retry`.

**Lesson.** Retrieval is no longer the bottleneck: perfect retrieval adds nothing, and Haiku loses most points applying
rules it has. The stronger model is the lever, at 15 times the price of the best Haiku bot; a checking step for Haiku,
figures and calculators, and a cleaner benchmark are the likelier gains from here. A cause classifier needs its labels
checked one by one: on its own it blamed the grader for plain answer errors and for the points bug.
