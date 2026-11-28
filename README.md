# Retrieval for a Swiss Social Insurance Chatbot

We build and compare several RAG chatbots on a corpus of Swiss social insurance law. The benchmark is the federal
exam for the *Sozialversicherungs-Fachmann/-Fachfrau mit eidg. Fachausweis* (FEAS), graded against the official
solutions.

---

## 1 Goals

* **Compare methods on one benchmark:** bare models, web search, BM25 / dense / hybrid RAG, reranking, a structure
  graph, a concept graph (HippoRAG 2).
* **Compare a weak and a strong model** (Haiku 5.5 and Opus 5.5), and see whether retrieval lifts the weak model to
  the level of the strong one.

---

## 2 Methods

| Element | Setting |
|---|---|
| Benchmark | FEAS exam papers 2017–2025 with official solutions, 11 subjects (AHV, IV, UV, BV, ALV, EO/FZ, MV, EL, coordination, law, social security); weighted by exam points |
| Split | **Test: 2025, 433 German questions** (only for finished systems); development: 2017–2024 |
| Grader | Haiku 5.5 against the official solution and marking notes, credit for follow-on errors; hand check: 17 of 23 agree, 6 too strict, none too generous |
| Corpus | 478k passages (164k German): Fedlex acts and ordinances in every historical version, federal directives by margin number, BV supervisory texts, AHV/IV leaflets; each with its reference and validity window, so the bot sees the law in force in the exam year |
| Search | BM25 (SQLite FTS5) with a Haiku-written search plan; dense: Qwen3-Embedding-8B, brute-force cosine; hybrid: reciprocal rank fusion; reranking: one listwise Haiku call over the top 50 |
| Graphs | structure graph (citation and next-article edges, personalized PageRank); concept graph as in HippoRAG 2 (165k triples extracted by Haiku, synonym edges, PageRank) |
| Bot | search → 20 Fedlex articles + 5 other passages (about 32k characters) before the question → one answer call |
| Models | Claude Haiku 5.5 and Opus 5.5; web search = Claude's own search and fetch, exam sites blocked |
| Harness | [Inspect AI](https://inspect.aisi.org.uk/); every run logged with config and per-question trace |

---

## 3 Results

### 3.1 Score and cost by setup

![Cost vs score](results/cost_vs_score.png)

* Test set: the 433 German questions of the 2025 exam; score = share of exam points. One system's score is accurate
  to about ± 1.5 (standard error); differences below are paired on the same questions. Example questions (from the
  development set) are in the Appendix.
* For Opus: 87.1 from memory (grade: 5.4 of 6, pass: 4), 89.8 with web search (grade: 5.6), **93.3 with dense RAG
  (grade: 5.8)**. Dense RAG beats web search by +3.5 ± 1.1.
* For Haiku, retrieval is the step that matters: 65.4 from memory (grade: 4.1), 74.6 with web search (grade: 4.6),
  82–87 with any search over our own corpus (grade: 5.1–5.5). Hybrid + rerank RAG beats web search by
  **+12.2 ± 1.7**.
* Price: API-equivalent per 100 questions from the logged tokens (grader, embeddings and web search fees left out).
  Haiku bots cost $0.19–0.64, Opus bots $3.2–10. Haiku with hybrid RAG and reranking (86.9) matches Opus from
  memory (87.1) at a fifth of the price.

### 3.2 Better search, little better score

![Recall vs score](results/recall_vs_score.png)

* Recall@20 (share of the articles cited in the official solutions that the search returns, on development items)
  rises from 64% to 90% across the six Haiku RAG systems; the test score rises from 82.2 to 86.9.
* The plain dense search (no model call before the answer) is level with everything built before it: the two
  graphs, BM25 with a search plan. Hybrid and reranking add +0.9 and +0.7, each within the noise.

### 3.3 Why points are lost

![Diagnosis](results/diagnosis.png)

394 German development questions (2024 plus the 2023 BV paper), Haiku and Opus with the same dense passages.
Each answer below full points got one cause, assigned by Haiku from question, solution, passages, answer and
grading. 71 Haiku and 27 Opus answers were checked.

* **The stronger model is the lever:** with the same passages Opus scores +8.8 ± 1.8 higher (91.8 vs 83.0) and
  loses half the points (17.0 → 8.2), mostly where the rule was in the passages and Haiku misapplied it.
* **A cause is counted only where points were lost.** Both models got the same passages, so the search missed the
  same rules; but Opus often knew them anyway: of the 24 items Haiku lost mainly to a search miss, Opus got 17 fully
  right. Hence the second bar reads "rule not in passages, model didn't know it".
* **Perfect retrieval does not help Haiku:** putting the articles the solution cites into the prompt gives
  82.5 vs 83.0. The cited article was already there in 79 of 95 cases.
* About 2 points for each model are the benchmark itself: grader or solution mistakes (Haiku 1.0, Opus 0.8, e.g.
  a key that follows the accident insurance financing before 2017) and a points bug in split questions (1.1, 1.2).

---

## 4 Discussion

* **Retrieval is worth it, but the model decides.** Our own corpus with the law in force at the exam date beats web
  search for both models. Beyond a decent search, extra recall barely shows: Haiku misapplies rules it was given,
  and Opus knows rules it was not given.
* **Graphs did not pay off on exam questions.** 90% of citations stay inside one act, so the structure graph cannot
  get far from its entry articles; the concept graph's walk is dominated by its embedding seeds. Multi-hop and
  overview questions, where graphs should help, were not measured.
* **Noise.** ± is one standard error over questions; a difference of 2–3 points between Haiku systems is within it.
  About 6 of 100 questions get a different grade when the same answers are graded again.
* **Limits.** German only; one exam year as test set; one Opus run per system; an LLM grader. Searches, prompts and
  settings were chosen on development items only, so the test scores are clean.

---

## 5 Reproduce

1. `git clone https://github.com/davidmoser/ssi_rag_public.git && cd ssi_rag_public && uv sync`
2. Collect the sources into `raw/` and `text/` (`collectors/`, one script per source, rules in
   `collectors/README.md`; set `SSI_RAG_CONTACT` to an email or URL for the User-Agent). `meta/manifest.jsonl`
   lists every file we used with its URL and sha256.
3. Build the benchmark: download the exams (`uv run collectors/feas_exams.py fetch`), extract the items as in
   `collectors/FEAS_ITEMS.md` (Claude agents, so the wording will differ slightly from ours), then
   `uv run benchmark/build.py v3 -` (v3 is the version the eval task reads by default).
4. Build the corpus and indexes: `uv run bot/corpus/passages.py`, `uv run bot/sources/law.py build`,
   `uv run bot/sources/dense.py run` and `pack` (needs `NEBIUS_API_KEY`).
5. Run a system on the test set (Claude Code logged in):
   `uv run benchmark/inspect_cc.py eval benchmark/ssi_rag_eval.py --model claudecode/haiku -T system=haiku-dense-rag -T langs=de --log-dir benchmark/logs`
   (systems in `bot/configs/`, one question: `uv run bot/ask.py haiku-dense-rag "<question>"`).
6. Figures and their data: `uv run benchmark/analysis/writeup.py` → `results/`.

The project history, phase by phase, is in `JOURNAL.md`; all runs in `benchmark/RESULTS.md`.

---

## 6 Further work

* **Calibration:** the exam rewards a clear answer; an adviser needs to know when to say "special case, check with
  the office". Ask the bot for a confidence per answer and check on development items whether low confidence goes
  with lost points, before prompting it to be more modest.
* **Fix the benchmark:** split questions that keep the whole question's points; give the bot the exam's annex tables
  (pension scale, EO table) that candidates get with the paper; a second grader check.
* **Graphs on multi-hop questions:** questions that chain rules across acts, e.g. coordination between insurances,
  or ask for an overview. That is where the structure and concept graphs should help, and we did not measure it.
* **Real questions:** exam questions are written by experts, in the law's own words and with all facts given. People
  ask in everyday language, leave facts out or get them wrong; practitioners ask about unusual cases. A set of real
  questions from both groups would show how far the exam score carries to actual use, which is what such a bot
  would be built for.

---

## Appendix: three questions

Development items (2024 exam), paraphrased in English; answer excerpts are the bots' own output (German). Scores
are the share of the item's points. "Sources only" = told to use the passages alone, not its own knowledge.

| Item | Haiku (2 runs) | Haiku, sources only | Opus | Opus, sources only |
|---|---|---|---|---|
| A. Maternity allowance, early end (EO/FZ 6) | 1.0 / 1.0 | 1.0 | 1.0 | 1.0 |
| B. Helplessness of a 2-year-old (IV 8.1-b) | 0.17 / 0.33 | 0.17 | 1.0 | 1.0 |
| C. Survivors' pensions, reduction (MV 7.2) | 1.0 / 1.0 | 0.2 | 1.0 | 0.25 |

**A. When does the maternity allowance end early? Name the situations and the legal basis.**
Solution: when the mother takes up work again, or dies; Art. 16d Abs. 3 EOG.
All four answers get both situations and the article, and add the exception in force since 1 July 2024 for mothers
attending parliament sessions without a substitute, e.g. Opus: *"Ausnahme (seit 1.7.2024): Der Anspruch endet
nicht vorzeitig, wenn die Mutter als Ratsmitglied an Rats- und Kommissionssitzungen eines Parlaments teilnimmt"*.
Takeaway: a typical article lookup, solved by every variant; the passages bring the current wording.

**B. Laura, two years old, needs help from others in all everyday activities. Does she get a helplessness
allowance of the severe degree?**
Solution: no. At two, healthy children also need help in most activities, so only the need beyond that of a child
of the same age counts, and the severe degree is not reached.
Both models cite the right rule, Art. 37 Abs. 4 IVV (only the extra need counts). Haiku states it in part a) and
then ignores it: *"Laura ist laut Sachverhalt in allen ATL regelmässig und erheblich auf Hilfe angewiesen. Dies
ist erfüllt."* and concludes *"Anspruch auf eine Hilflosenentschädigung schweren Grades"*. Opus applies it:
*"Der Satz «auf Hilfe in allen Lebensverrichtungen angewiesen» genügt bei einem Kleinkind deshalb nicht für eine
schwere Hilflosigkeit."*
Takeaway: the most common loss for Haiku, the right rule in hand but misapplied; no better search fixes it.

**C. A widow and her five children get survivors' pensions from the military insurance on an insured income of
CHF 80,000. By how much are the pensions reduced per year?**
Solution: CHF 12,000 (widow 40% + five orphans 75% = 115% = CHF 92,000, capped at the insured income; Art. 56
MVG).
With their own knowledge both models compute 32,000 + 60,000 − 80,000 = 12,000. Opus cites the rates correctly
(Art. 52 and 53 MVG); Haiku cites Art. 40 and 42 MVG, which are about disability pensions, and still gets full
points. Told to use the passages only, both find the cap (Art. 56) but not the rates, and stop: *"Die Ansätze der
Witwen- und Waisenrenten der MV ... sind nicht in den Quellen gefunden"* (Opus).
Takeaway: the model's own knowledge fills gaps in the search, which is why perfect retrieval adds little; and the
grader checks the result more than the citations.
