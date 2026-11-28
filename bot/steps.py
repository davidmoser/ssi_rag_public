"""Pipeline steps. Each step is `async def step(state: BotState, **params)`, named in a config's `steps` list
with its params (`- past_exams: {k: 5}`). A step changes `state.messages` (adds material), sets `state.output` (an
answer) and appends one record to `state.trace` saying what it did.

Do not change what a step does once a frozen config uses it: add a parameter whose default keeps the old behaviour,
or a new step.
"""
from inspect_ai.model import ContentText, get_model

from bot.sources import past_exams as past_exams_source


async def past_exams(state, k: int = 5):
    """The k best-matching earlier FEAS exam tasks with official solutions (same subject and language, years before
    the law date), put before the question in the user message."""
    q = state.question
    found = past_exams_source.index().search(q.query, q.subject, q.lang, str(q.as_of), k)
    state.trace.append({"step": "past_exams", "k": k, "ids": [p["id"] for p in found]})
    if found:
        msg = state.messages[-1]
        content = msg.content if isinstance(msg.content, list) else [ContentText(text=msg.content)]
        msg.content = [ContentText(text=past_exams_source.render(found, str(q.as_of))), *content]


async def generate(state):
    """One model call on the messages so far; its output is the answer. Tool calls the model made on its own (MCP
    servers in the model args) are in the output metadata."""
    cfg = state.config
    model = get_model(cfg["model"], **(cfg.get("model_args") or {}))
    state.output = await model.generate(state.messages)
    state.trace.append({"step": "generate", "model": cfg["model"],
                        "tool_calls": len((state.output.metadata or {}).get("tool_calls") or [])})


async def logic_check(state, domain: str):
    """After `generate`: check the draft with the symbolic layer (bot/logic); replaces the answer only if it revises."""
    from bot.logic.check import check  # imported here so that other systems do not load Z3
    cfg = state.config
    model = get_model(cfg["model"], **(cfg.get("model_args") or {}))
    revised, record = await check(model, state.messages, state.question, state.output.completion, domain)
    state.trace.append(record)
    if revised is not None:
        state.output = revised


async def law_rag(state, k_fedlex: int = 20, k_other: int = 5, near: int = 2, plan_model: str = "claudecode/haiku",
                  plan_effort: str = "low", max_chars: int = 2500):
    """Passages of our law corpus before the question (phase 3): one cheap model call writes search terms and likely
    articles (bot/sources/law_query.plan), then k_fedlex acts/ordinances articles (question, terms, named articles
    and their neighbours within `near`) and k_other directive / OAK / leaflet passages (question, terms, named Rz),
    each valid in the item's law year. Each passage is cut to max_chars."""
    from bot.sources import law_query
    q = state.question
    model = get_model(plan_model, effort=plan_effort)
    plan = await law_query.plan(model, q.query, q.lang)
    fed, fed_rec = law_query.retrieve(q.query, q.lang, q.as_of, plan, k=k_fedlex, sources=["fedlex"], near=near)
    other, other_rec = (law_query.retrieve(q.query, q.lang, q.as_of, {**plan, "articles": []}, k=k_other,
                                           sources=["bsv_vollzug", "oak_bv", "ahv_iv_merkblaetter"])
                        if k_other else ([], {"lists": {}}))
    block = law_query.render(fed + other, q.as_of, max_chars)
    state.trace.append({"step": "law_rag", "plan_model": plan_model, "plan": plan, "k_fedlex": k_fedlex,
                        "k_other": k_other, "near": near, "fedlex_lists": fed_rec["lists"],
                        "other_lists": other_rec["lists"], "refs": [p["ref"] for p in fed + other],
                        "pids": [p["pid"] for p in fed + other], "chars": len(block)})
    msg = state.messages[-1]
    content = msg.content if isinstance(msg.content, list) else [ContentText(text=msg.content)]
    msg.content = [ContentText(text=block), *content]


async def graph_rag(state, k_fedlex: int = 20, k_other: int = 5, k_labels: int = 10, alpha: float = 0.5,
                    rev: float = 1.0, hub: float = 0.0, w_named: float = 1.0, w_label: float = 0.5, entry: str = "both",
                    w_next: float = 0.0, plan_model: str = "claudecode/haiku", plan_effort: str = "low", max_chars: int = 2500):
    """Passages chosen from the structure graph (phase 4 step 1, bot/sources/graph.py), no search over passage text:
    one cheap model call names entry articles and heading keywords; seeds = those articles + the articles whose
    headings match the keywords and the question; personalized PageRank over the citation edges (and, w_next > 0, the
    next-article edges) valid in the item's law year picks k_fedlex articles and k_other directive / OAK / leaflet passages. Same rendering as law_rag."""
    from bot.sources import graph, law_query
    q = state.question
    model = get_model(plan_model, effort=plan_effort)
    plan = await graph.plan(model, q.query, q.lang)
    found, rec = graph.index().retrieve(q.query, q.lang, q.as_of, plan, k_fedlex=k_fedlex, k_other=k_other,
                                        k_labels=k_labels, alpha=alpha, rev=rev, hub=hub, w_named=w_named,
                                        w_label=w_label, entry=entry, w_next=w_next)
    block = law_query.render(found, q.as_of, max_chars, header=graph.HEADER)
    state.trace.append({**rec, "step": "graph_rag", "plan_model": plan_model, "plan": plan,
                        "refs": [p["ref"] for p in found], "pids": [p["pid"] for p in found], "chars": len(block)})
    msg = state.messages[-1]
    content = msg.content if isinstance(msg.content, list) else [ContentText(text=msg.content)]
    msg.content = [ContentText(text=block), *content]


async def concept_rag(state, k_fedlex: int = 20, syn: str | None = "syn_abbr", th: float = 0.8,
                      filter_model: str = "claudecode/haiku", filter_effort: str = "low", max_chars: int = 2500):
    """Passages chosen from the concept graph (phase 4 step 2, bot/sources/concept_query.py, as in HippoRAG 2): the
    question is embedded (Qwen3-Embedding-8B via Nebius) and matched to the extracted triples; one cheap model call
    keeps the fitting ones among the top 5; their phrases and (weakly) the question's nearest passages seed a
    personalized PageRank over relation, passage-phrase and synonym edges (table `syn`, threshold `th`), which picks
    k_fedlex Fedlex articles valid in the item's law year. German Fedlex only, without OR and ZGB. Same rendering as
    law_rag."""
    import asyncio
    from bot.sources import concept_query, law_query
    from bot.sources.concept_embed import embed_queries
    q = state.question
    ci = concept_query.index()
    qvec = (await asyncio.to_thread(embed_queries, [q.query]))[0]
    cands = ci.candidates(qvec)
    keep, error = [], None
    try:
        keep = await concept_query.filter_triples(get_model(filter_model, effort=filter_effort), q.query, cands)
    except Exception as e:  # noqa: BLE001  an unreadable filter reply leaves the passage similarity alone
        error = repr(e)[:500]
    found, rec = ci.retrieve(qvec, cands, keep, str(q.as_of), k=k_fedlex, syn=syn, th=th)
    passages = ci.passages(found, str(q.as_of))
    block = law_query.render(passages, q.as_of, max_chars, header=concept_query.HEADER)
    state.trace.append({**rec, "step": "concept_rag", "filter_model": filter_model, "syn": syn, "th": th,
                        "candidates": [{"text": c["text"], "sim": round(c["sim"], 4)} for c in cands],
                        "kept": [cands[i]["text"] for i in keep], "filter_error": error,
                        "refs": [p["ref"] for p in passages], "pids": [p["pid"] for p in passages],
                        "chars": len(block)})
    msg = state.messages[-1]
    content = msg.content if isinstance(msg.content, list) else [ContentText(text=msg.content)]
    msg.content = [ContentText(text=block), *content]


async def dense_rag(state, k_fedlex: int = 20, k_other: int = 5, max_chars: int = 2500, header: str = "dense",
                    gold: bool = False):
    """Phase 5 dense RAG (bot/sources/dense.py): the question embedded (Qwen3-Embedding-8B via Nebius, query
    instruction), the k_fedlex nearest Fedlex articles and k_other nearest directive / OAK / leaflet passages valid
    in the item's law year, one per reference. No model call. German only. Same rendering as law_rag.

    Phase 6 diagnosis (development items only): header="only" asks for an answer from the passages alone;
    gold=true puts the articles cited with their act in the official solution (question.solution) first, uncut,
    and drops them from the search results (perfect retrieval of what the solution cites)."""
    import asyncio
    from bot.sources import dense, law_query
    from bot.sources.concept_embed import embed_queries
    q = state.question
    dense.index(q.lang)  # load once, outside the threads
    qvec = (await asyncio.to_thread(embed_queries, [q.query]))[0]
    found, rec = dense.dense_retrieve(qvec, q.lang, str(q.as_of), k_fedlex, k_other)  # not in a thread: one SQLite connection
    gold_rec, uncut = {}, frozenset()
    if gold:
        cited, missing = _solution_articles(q)
        uncut = frozenset(p["pid"] for p in cited)
        found = cited + [p for p in found if p["pid"] not in uncut and p["ref"] not in {c["ref"] for c in cited}]
        gold_rec = {"gold_refs": [p["ref"] for p in cited], "gold_missing": missing}
    head = {"dense": dense.HEADER_DENSE, "only": dense.HEADER_ONLY}[header]
    block = law_query.render(found, q.as_of, max_chars, header=head, uncut=uncut)
    state.trace.append({**rec, "step": "dense_rag", "k_fedlex": k_fedlex, "k_other": k_other,
                        **({"header": header} if header != "dense" else {}), **gold_rec,
                        "refs": [p["ref"] for p in found], "pids": [p["pid"] for p in found], "chars": len(block)})
    msg = state.messages[-1]
    content = msg.content if isinstance(msg.content, list) else [ContentText(text=msg.content)]
    msg.content = [ContentText(text=block), *content]


def _solution_articles(q) -> tuple[list[dict], list[str]]:
    """Articles cited with their act in the official solution, valid at the item's law date (one version each), and
    the citations not in the corpus. Development items only: refuses a test-year question."""
    import sys
    from pathlib import Path
    if str(q.as_of) >= "2025":
        raise ValueError("gold articles: test item (2025), never put solution material into its prompt")
    root = Path(__file__).resolve().parents[1]
    for d in (root / "benchmark" / "analysis", root / "collectors"):
        if str(d) not in sys.path:
            sys.path.insert(0, str(d))
    from law_search import gold
    from bot.sources.law import index
    found, missing = [], []
    for sr, art in sorted(gold(q.solution or "")):
        rows = index().article(sr, art, q.lang, str(q.as_of))
        if rows:
            found.append(rows[-1])
        else:
            missing.append(f"{sr} Art. {art}")
    return found, missing


async def hybrid_rag(state, k_fedlex: int = 20, k_other: int = 5, near: int = 2, w_dense: float = 2.0,
                     per_list: int = 30, plan_model: str = "claudecode/haiku", plan_effort: str = "low",
                     max_chars: int = 2500):
    """Phase 5 hybrid RAG: the search of law_rag (one cheap model call for terms and articles, BM25 lists) and the
    dense list of dense_rag, merged by RRF with the dense list weighted w_dense (bot/sources/dense.hybrid_retrieve).
    German only. Same rendering as law_rag."""
    import asyncio
    from bot.sources import dense, law_query
    from bot.sources.concept_embed import embed_queries
    q = state.question
    dense.index(q.lang)
    plan = await law_query.plan(get_model(plan_model, effort=plan_effort), q.query, q.lang)
    qvec = (await asyncio.to_thread(embed_queries, [q.query]))[0]
    found, rec = dense.hybrid_retrieve(qvec, q.query, q.lang, str(q.as_of), plan, k_fedlex, k_other, near, w_dense,
                                       per_list)  # not in a thread: one SQLite connection
    block = law_query.render(found, q.as_of, max_chars, header=dense.HEADER_HYBRID)
    state.trace.append({**rec, "step": "hybrid_rag", "plan_model": plan_model, "plan": plan, "k_fedlex": k_fedlex,
                        "k_other": k_other, "near": near, "w_dense": w_dense, "per_list": per_list,
                        "refs": [p["ref"] for p in found], "pids": [p["pid"] for p in found], "chars": len(block)})
    msg = state.messages[-1]
    content = msg.content if isinstance(msg.content, list) else [ContentText(text=msg.content)]
    msg.content = [ContentText(text=block), *content]


async def hybrid_rerank(state, k_fedlex: int = 20, k_other: int = 5, n_cands: int = 50, near: int = 2,
                        w_dense: float = 2.0, per_list: int = 30, plan_model: str = "claudecode/haiku",
                        plan_effort: str = "low", rerank_model: str = "claudecode/haiku", rerank_effort: str = "low",
                        max_chars: int = 2500):
    """Phase 5 step 5: the hybrid search of hybrid_rag picks n_cands Fedlex articles; one more cheap model call ranks
    them (bot/sources/rerank.py, listwise) and the first k_fedlex go into the prompt. The k_other directive / OAK /
    leaflet passages come from the hybrid search as in hybrid_rag, not reranked. If the reranking call fails or its
    reply cannot be read, the hybrid order is kept (recorded in the trace). German only. Same rendering as law_rag."""
    import asyncio
    from bot.sources import dense, law_query, rerank
    from bot.sources.concept_embed import embed_queries
    q = state.question
    dense.index(q.lang)
    plan = await law_query.plan(get_model(plan_model, effort=plan_effort), q.query, q.lang)
    qvec = (await asyncio.to_thread(embed_queries, [q.query]))[0]
    found, rec = dense.hybrid_retrieve(qvec, q.query, q.lang, str(q.as_of), plan, n_cands, k_other, near, w_dense,
                                       per_list)  # not in a thread: one SQLite connection
    cands, other = found[:n_cands], found[n_cands:]
    other = [p for p in other if p["source"] != "fedlex"]
    cands = [p for p in cands if p["source"] == "fedlex"]
    ranking, reply, error = [], None, None
    try:
        out = await get_model(rerank_model, effort=rerank_effort).generate(
            rerank.prompt(q.query, [dense.text_of(p) for p in cands]))
        reply = out.completion
        ranking = rerank.parse_ranking(reply, len(cands))
    except Exception as e:  # noqa: BLE001  an unreadable or failed reranking keeps the hybrid order
        error = repr(e)[:500]
    chosen = [cands[j] for j in rerank.order(ranking, len(cands))[:k_fedlex]]
    block = law_query.render(chosen + other, q.as_of, max_chars, header=dense.HEADER_HYBRID)
    state.trace.append({**rec, "step": "hybrid_rerank", "plan_model": plan_model, "plan": plan,
                        "rerank_model": rerank_model, "candidates": [p["ref"] for p in cands], "ranking": ranking,
                        "rerank_reply": (reply or "")[:2000], "rerank_error": error, "k_fedlex": k_fedlex,
                        "k_other": k_other, "n_cands": n_cands, "near": near, "w_dense": w_dense,
                        "per_list": per_list, "refs": [p["ref"] for p in chosen + other],
                        "pids": [p["pid"] for p in chosen + other], "chars": len(block)})
    msg = state.messages[-1]
    content = msg.content if isinstance(msg.content, list) else [ContentText(text=msg.content)]
    msg.content = [ContentText(text=block), *content]


STEPS = {"past_exams": past_exams, "dense_rag": dense_rag, "hybrid_rag": hybrid_rag, "hybrid_rerank": hybrid_rerank, "law_rag": law_rag, "graph_rag": graph_rag, "concept_rag": concept_rag,
         "generate": generate, "logic_check": logic_check}
