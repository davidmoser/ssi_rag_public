"""SSI RAG benchmark task for Inspect.

Each item of a frozen version (benchmark/<version>/items.jsonl) becomes one sample: the exam context, question and
options (lettered A, B, ...) plus attached images (tables printed in the exam or handed out with it).
Scoring per item kind:
  single_choice / true_false / matching   exact: the letter(s) in the answer's final "ANSWER:" line
  open / table                            model-graded against the official solution and marking notes:
                                          the grader awards points like an examiner; score = share of points (0..1)
Metrics: `score` (headline) is the share of exam points, each item weighted by the points it is worth in the exam
(`weight`, see benchmark/weights.py), with `score_stderr` and per subject and kind; `grade` gives the exam grade per
subject and an overall grade, all languages together (grading scale and regulations of the exam).

Web search: -T web=true gives the model Anthropic's web search and fetch tools, with the exam's own sites blocked
(blocked_domains). Check the logs for pages that may contain the official solutions.

Bot systems: -T system=<name> answers with the SSI RAG bot configuration bot/configs/<name>.yaml (model, prompt and
steps, see bot/pipeline.py), e.g. opus-memory, opus-past-exams, opus-opencaselaw-mcp. Pass the config's model as
--model too (checked), so the log's model column is right. The run records the config text and sha256 in its
metadata, each sample the bot's trace (`bot_trace`: what each step did, e.g. the passages retrieved). Without
-T system, the bare model given by --model answers with the exam system prompt (and -T web=true on the API route).

Filters (comma-separated, empty = all): subjects, langs, kinds; years (exam years, also ranges: "2025" = test set,
the default; "2017-2024" = development set; "all"); papers adds whole papers to that selection ("2023:bv,2022:bv":
year:subject pairs, e.g. to fill a subject missing from a year); include_flagged=false drops items whose
extraction was flagged as uncertain. The grader is the model role "grader" (default below); keep it fixed when
comparing systems. By default
both answers and grading go through the Claude subscription (claudecode/<model>, run with benchmark/inspect_cc.py).

Examples (see benchmark/README.md before running; runs cost money):
  uv run inspect eval benchmark/ssi_rag_eval.py --model anthropic/claude-sonnet-5-5 -T subjects=bv -T langs=de
  uv run inspect eval benchmark/ssi_rag_eval.py --model anthropic/claude-opus-5-5 \\
      --metadata system=claude-opus-5-5 --log-dir benchmark/logs     # grader: Haiku 5.5 (default)
"""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

from inspect_ai import Task, task
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.model import ChatMessageUser, ContentImage, ContentText, get_model
from inspect_ai.scorer import Score, SampleScore, Target, metric, scorer
from inspect_ai.solver import Generate, TaskState, generate, solver, system_message, use_tools
from inspect_ai.tool import web_search

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from bot import pipeline, prompts  # noqa: E402  (also registers the claudecode/<model> provider)
from bot.sources import past_exams  # noqa: E402
# checked against hand grading 2026-10-28 (then via the API); via the Claude subscription since 2026-10-30
DEFAULT_GRADER = "claudecode/claude-haiku-5-5"
# web=true: the exam's own sites are blocked so the model cannot look up the official solutions
EXAM_DOMAINS = "feas-fias-svs.ch,examen.portail-ais.ch"
CHOICE_KINDS = {"single_choice", "multiple_choice", "true_false", "matching"}
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
LANG_NAMES = prompts.LANG_NAMES

CHOICE_INSTRUCTION = """Choose the correct option{plural}. You may reason briefly first. End your answer with a final \
line of the form "ANSWER: <letter>"{multi}."""
OPEN_INSTRUCTION = """Answer the question as you would in the written exam."""
FILL_INSTRUCTION = """Fill in every gap marked ____, in order. Give one line per gap: the gap number and the text \
that belongs there (show calculations where the question asks for them)."""

GRADER = """You are an examiner marking a written answer in the Swiss federal professional examination for social \
insurance specialists ({as_of}). Mark it against the official solution and the official marking notes, the way the \
examiners would.

[Context given to the candidate]
{context}

[Question]
{question}

[Official solution]
{solution}

[Official marking notes]
{notes}

[Points available]
{points}

[Candidate's answer]
{answer}

Rules:
- Award points for each element of the official solution the candidate gets right, following the marking notes \
(points per element, accepted alternatives, maximums). Without marking notes, weigh the elements of the solution \
sensibly.
- Accept equivalent wording, other languages' terms and correct legal references in another form. Amounts and \
results must match (rounding as in the solution is fine).
- Follow-on errors: deduct a mistake only once, in the step where it is made. Later steps that are done correctly \
but carry the wrong figure forward earn their points.
- Do not award points for content that is not in the official solution unless it is clearly correct and the notes \
allow alternatives.
- Ignore length and style.

Write your reasoning in English, whatever the language of the question and answer. First list briefly which \
elements are correct, partly correct or missing. Then end with a final line \
"SCORE: <share of available points achieved, a number between 0 and 1>"."""


def load_items(version: str = "v0") -> list[dict]:
    return [json.loads(line) for line in open(HERE / version / "items.jsonl")]


def _split(value: str | int | None) -> set[str]:  # Inspect passes -T years=2024 as an int
    return {v.strip() for v in str(value if value is not None else "").split(",") if v.strip()}


def _years(value: str) -> set[str]:
    """"2025", "2017-2024", "2019,2021", "all" -> set of exam years (empty = all)."""
    out = set()
    for part in _split(value):
        if part == "all":
            return set()
        lo, _, hi = part.partition("-")
        out |= {str(y) for y in range(int(lo), int(hi or lo) + 1)}
    return out


def _papers(value: str) -> set[tuple[str, str]]:
    """"2023:bv,2022:bv" -> {("2023", "bv"), ("2022", "bv")}: whole papers added to the year/subject selection."""
    out = set()
    for part in _split(value):
        year, sep, subject = part.partition(":")
        if not sep or not year.isdigit() or not subject:
            raise ValueError(f"papers: expected year:subject, got {part!r}")
        out.add((year, subject))
    return out


def to_sample(it: dict, version: str) -> Sample:
    parts = []
    if it["context"]:
        parts.append(it["context"])
    parts.append(it["question"])
    if it["kind"] in CHOICE_KINDS:
        parts.append("\n".join(f"{LETTERS[i]}. {opt}" for i, opt in enumerate(it["options"])))
        multi = len(it["correct"]) > 1
        parts.append(CHOICE_INSTRUCTION.format(plural="s" if multi else "",
                                               multi=", several letters separated by commas" if multi else ""))
        target = [LETTERS[it["options"].index(c)] for c in it["correct"] if c in it["options"]]
    else:
        parts.append(FILL_INSTRUCTION if "____" in it["question"] else OPEN_INSTRUCTION)
        target = it["answer"]
    header = f"{it['subject_name']} – task {it['task']}" + (f": {it['task_title']}" if it["task_title"] else "") + \
             f", question {it['number']}" + \
             (f" ({it['points']:g} point{'' if it['points'] == 1 else 's'})" if it["points"] is not None else "")
    content = [ContentText(text=header + "\n\n" + "\n\n".join(parts))]
    for att in it["attachments"]:
        content.append(ContentImage(image=str(HERE / version / att)))
    return Sample(
        id=it["id"],
        # only the question here, so the viewer's sample list shows it; the system prompt is added by the
        # system_message solver from the metadata (as_of, language)
        input=[ChatMessageUser(content=content)],
        target=target,
        metadata={**{k: it[k] for k in ("lang", "subject", "kind", "task", "number", "points", "as_of",
                                        "context", "question", "options", "correct", "answer", "notes", "flagged")},
                  "weight": it.get("weight"), "weight_source": it.get("weight_source"),
                  "language": LANG_NAMES[it["lang"]]},
    )


_WEIGHTS: dict[str, float] = {}


def _weight(s: SampleScore) -> float:
    """Exam points of the item: from the sample metadata (v2+), else looked up by item ID in the newest benchmark
    version (for runs scored before weights existed; revised IDs match by their base ID)."""
    md = s.sample_metadata or {}
    if md.get("weight") is not None:
        return float(md["weight"])
    if not _WEIGHTS:
        newest = max(HERE.glob("v*/items.jsonl"), key=lambda p: int(p.parent.name[1:]))
        for line in open(newest):
            it = json.loads(line)
            _WEIGHTS[re.sub(r"-r\d+$", "", it["id"])] = float(it.get("weight") or 1.0)
    return _WEIGHTS.get(re.sub(r"-r\d+$", "", str(s.sample_id)), 1.0)


def _shares(scores: list[SampleScore], key) -> dict[str, float]:
    """Share of exam points (sum score x weight / sum weight) per group; key(s) gives the group."""
    num, den = {}, {}
    for s in scores:
        w, g = _weight(s), key(s)
        num[g] = num.get(g, 0.0) + s.score.as_float() * w
        den[g] = den.get(g, 0.0) + w
    return {g: num[g] / den[g] for g in sorted(num) if den[g]}


def _md(field):
    return lambda s: str((s.sample_metadata or {}).get(field))


@metric(name="score")
def score_metric():
    """Headline: share of exam points over all items (each item weighted by the points it is worth in the exam)."""
    def calc(scores: list[SampleScore]) -> float:
        return _shares(scores, lambda s: "all").get("all", 0.0)
    return calc


@metric(name="score_stderr")
def score_stderr():
    """Standard error of `score` (weighted mean, ratio estimator)."""
    def calc(scores: list[SampleScore]) -> float:
        n = len(scores)
        if n < 2:
            return 0.0
        ws = [_weight(s) for s in scores]
        xs = [s.score.as_float() for s in scores]
        m = sum(w * x for w, x in zip(ws, xs)) / sum(ws)
        return (n / (n - 1) * sum((w * (x - m)) ** 2 for w, x in zip(ws, xs))) ** 0.5 / sum(ws)
    return calc


@metric(name="score_by_subject")
def score_by_subject():
    def calc(scores: list[SampleScore]) -> dict[str, float]:
        return {f"score {SUBJECT_LABELS.get(k, k)}": v for k, v in _shares(scores, _md("subject")).items()}
    return calc


@metric(name="score_by_kind")
def score_by_kind():
    def calc(scores: list[SampleScore]) -> dict[str, float]:
        return {f"score {k}": v for k, v in _shares(scores, _md("kind")).items()}
    return calc


# Exam grades (FEAS Berufsprüfung): grading scale BP-2026_Notenschluessel.pdf (60% of a paper's points = 4, half
# grades); exam regulations Ziff. 5.11/6.22: part grade = mean of its papers' grades, one decimal; overall = mean
# of the part grades. Health insurance (part 4) and the oral positions of parts 6 and 10 are not in the benchmark.
GRADE_SCALE = [(92, 6), (84, 5.5), (76, 5), (68, 4.5), (60, 4), (50, 3.5), (40, 3), (30, 2.5), (20, 2), (10, 1.5),
               (0, 1)]
EXAM_PARTS = [("01 AHV", ["ahv"]), ("02 IV", ["iv"]), ("03 UV", ["uv"]), ("05 BV", ["bv"]),
              ("06 Soziale Sicherheit", ["soziale_sicherheit"]), ("07 ALV", ["alv"]), ("08 EO/FZ+MV", ["eo_fz", "mv"]),
              ("09 Recht+Koordination", ["recht", "koordination"]), ("10 EL", ["el"])]
# subject labels with the exam's paper numbers (zero-padded so the viewer sorts them in exam order)
SUBJECT_LABELS = {"ahv": "01 AHV", "iv": "02 IV", "uv": "03 UV", "bv": "05 BV",
                  "soziale_sicherheit": "06 Soziale Sicherheit", "alv": "07 ALV", "eo_fz": "08a EO/FZ", "mv": "08b MV",
                  "recht": "09a Recht", "koordination": "09b Koordination", "el": "10 EL"}


def _grade(share: float) -> float:
    return next(g for threshold, g in GRADE_SCALE if 100 * share >= threshold - 1e-9)


@metric(name="grade")
def grade_metric():
    """Exam grade per subject ("grade 01 AHV") and overall ("grade overall" = mean of the exam parts, a part with two
    subjects being their mean), all languages together, from the items present in the run (a 100-item sample gives
    noisy grades). Grades per language were dropped on 2026-11-02 (user)."""
    def calc(scores: list[SampleScore]) -> dict[str, float]:
        shares = _shares(scores, _md("subject"))
        out = {f"grade {SUBJECT_LABELS.get(subject, subject)}": _grade(share) for subject, share in shares.items()}
        parts = []
        for _, subjects in EXAM_PARTS:
            gs = [_grade(shares[s]) for s in subjects if s in shares]
            if gs:
                parts.append(round(sum(gs) / len(gs) + 1e-9, 1))
        if parts:
            out["grade overall"] = round(sum(parts) / len(parts) + 1e-9, 1)
        return out
    return calc


def parse_choice(text: str) -> list[str]:
    """Letters of the last 'ANSWER:' line ('ANSWER: B', 'ANSWER: A, C', '**ANSWER:** b', 'ANTWORT: A')."""
    # models sometimes translate the keyword into the question's language
    lines = [m.group(2) for m in re.finditer(r"(ANSWER|ANTWORT|R[ÉE]PONSE|RISPOSTA)\W*:?\W*([A-Za-z](?:\s*(?:,|and|und|et|e|&|\s)\s*[A-Za-z])*)\b", text, re.I)]
    if not lines:
        return []
    return sorted({c.upper() for c in re.findall(r"\b([A-Za-z])\b", lines[-1])})


def parse_score(text: str) -> float | None:
    """The grader's final 'SCORE: x' (share of points; runs before 2026-10-23 used 'GRADE: x')."""
    found = re.findall(r"(?:SCORE|GRADE)\W*:?\W*([01](?:[.,]\d+)?|\.\d+)", text)
    if not found:
        return None
    value = float(found[-1].replace(",", "."))
    return min(max(value, 0.0), 1.0)


# score (share of exam points) is the headline shown in the viewer's run list
@scorer(metrics=[score_metric(), score_stderr(), score_by_subject(), score_by_kind(), grade_metric()])
def ssi_rag_scorer(grader: str = DEFAULT_GRADER):
    async def score(state: TaskState, target: Target) -> Score:
        md = state.metadata
        answer = state.output.completion
        if md["kind"] in CHOICE_KINDS:
            given = parse_choice(answer)
            ok = given == sorted(target.target)
            return Score(value=1.0 if ok else 0.0, answer=",".join(given),
                         explanation=f"expected {','.join(sorted(target.target))}, got {','.join(given) or 'nothing'}")
        prompt = GRADER.format(as_of=md["as_of"], context=md["context"] or "(none)", question=md["question"],
                               solution=md["answer"] or "(see notes)", notes=md["notes"] or "(none)",
                               points=md["points"] if md["points"] is not None else "not stated", answer=answer)
        result = await get_model(role="grader", default=grader).generate(prompt)
        value = parse_score(result.completion)
        if value is None:
            return Score(value=0.0, answer=answer, explanation="grader gave no SCORE line:\n" + result.completion,
                         metadata={"grader_failed": True})
        return Score(value=value, answer=answer, explanation=result.completion)

    return score


@solver
def bot_system(config: dict):
    """Answer with the SSI RAG bot (bot/pipeline.py) instead of a single model call."""
    async def solve(state: TaskState, generate: Generate) -> TaskState:
        active = str(get_model())
        if active != config["model"]:
            raise ValueError(f"system {config['name']} uses {config['model']}; run with --model {config['model']} "
                             f"(got {active})")
        md, content = state.metadata, state.messages[-1].content
        question = pipeline.Question(
            text="\n\n".join(c.text for c in content if isinstance(c, ContentText)),
            images=[c.image for c in content if isinstance(c, ContentImage)],
            lang=md["lang"], as_of=str(md["as_of"]), subject=md["subject"], search_text=past_exams.item_query(md),
            solution=md["answer"] if str(md["as_of"]) < "2025" else None)  # only steps with gold=true read it
        result = await pipeline.answer(question, config)
        state.messages = result.messages + [result.output.message]
        state.output = result.output
        state.metadata["bot_trace"] = result.trace
        return state
    return solve


def _git_commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE, capture_output=True, text=True, check=True)
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=HERE, capture_output=True, text=True).stdout
        return out.stdout.strip() + ("-dirty" if dirty.strip() else "")
    except Exception:
        return "unknown"


@task
def ssi_rag(version: str = "v3", years: str = "2025", subjects: str = "", langs: str = "", kinds: str = "",
           include_flagged: bool = True, grader: str = DEFAULT_GRADER, web: bool = False,
           blocked_domains: str = EXAM_DOMAINS, system: str = "", papers: str = "") -> Task:
    config = pipeline.load_config(system) if system else None
    if config and web:
        raise ValueError("web=true is for bare-model runs only; tools of a bot system belong in its config")
    items = load_items(version)
    filters = {"as_of": _years(years), "subject": _split(subjects), "lang": _split(langs), "kind": _split(kinds)}
    extra = _papers(papers)
    items = [it for it in items if (all(not want or str(it[key]) in want for key, want in filters.items())
                                    or (str(it["as_of"]), it["subject"]) in extra and (not filters["lang"] or it["lang"] in filters["lang"])
                                    and (not filters["kind"] or it["kind"] in filters["kind"]))
             and (include_flagged or not it["flagged"])]
    items_file = HERE / version / "items.jsonl"
    return Task(
        dataset=MemoryDataset([to_sample(it, version) for it in items], name=f"ssi-rag-{version}"),
        solver=[bot_system(config)] if config else
        [system_message(prompts.SYSTEM["exam"])]
        + ([use_tools([web_search({"anthropic": {"blocked_domains": sorted(_split(blocked_domains))}})])] if web else [])
        + [generate()],
        scorer=ssi_rag_scorer(grader),
        name=f"ssi_rag_{version}",
        # shown in the viewer's run list; the scope tag (full / sample-n / subset) is added by benchmark/tag_logs.py
        tags=[version, f"years:{years or 'all'}", "web" if web or str(((config or {}).get("model_args") or {}).get("web")).lower() == "true" else "no-web", f"grader:{grader.split('/')[-1]}"] + ([f"system:{config['name']}"] if config else []),
        version=version,
        metadata={"benchmark_version": version, "items_sha256": hashlib.sha256(items_file.read_bytes()).hexdigest(),
                  "git_commit": _git_commit(), "filters": {k: sorted(v) for k, v in filters.items()},
                  "papers": sorted(f"{y}:{s}" for y, s in extra),
                  "include_flagged": include_flagged, "grader": grader, "items": len(items), "web": web,
                  "blocked_domains": sorted(_split(blocked_domains)) if web else [],
                  "bot_system": {k: config[k] for k in ("name", "sha256", "text")} if config else None},
    )
