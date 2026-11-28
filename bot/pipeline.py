"""The SSI RAG bot: answer one question with a named system configuration.

A system is a YAML file in bot/configs/<name>.yaml: the model (with its model args), the system prompt and a list of
steps run in order (bot/steps.py). Steps share one `BotState`: they add material to the prompt (sources), call the
model, and record what they did in the trace. The last step must leave an answer (`state.output`).

A configuration is frozen once a benchmark run has used it: change it only by copying it to <name>-v2.yaml, so every
run log keeps pointing to the system that produced it (the run records the config text and its sha256).

The same `answer()` serves the benchmark (benchmark/ssi_rag_eval.py, -T system=<name>) and the command line
(bot/ask.py). Models are called through Inspect's model API, so the claudecode/<model> provider (Claude Code on the
subscription, bot/claude_code_model.py) and every Inspect provider work.
"""
import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from inspect_ai.model import ChatMessage, ChatMessageSystem, ChatMessageUser, ContentImage, ContentText, ModelOutput

from bot import claude_code_model  # noqa: F401  registers the claudecode/<model> provider
from bot import prompts, steps

CONFIGS = Path(__file__).resolve().parent / "configs"
CONFIG_KEYS = {"description", "model", "model_args", "system_prompt", "steps"}


@dataclass
class Question:
    text: str                                   # the question as put to the model (with any answer instructions)
    lang: str                                   # de, fr, it
    as_of: str                                  # law date, e.g. "2025"
    subject: str | None = None                  # benchmark subject (ahv, bv, ...), used by sources that filter on it
    search_text: str | None = None              # text for retrieval queries; defaults to `text`
    images: list[str] = field(default_factory=list)  # image files or data: URLs attached to the question
    solution: str | None = None                 # official solution, development items only (diagnosis steps, never test items)

    @property
    def query(self) -> str:
        return self.search_text if self.search_text is not None else self.text


@dataclass
class BotState:
    question: Question
    config: dict
    messages: list[ChatMessage]
    trace: list[dict] = field(default_factory=list)
    output: ModelOutput | None = None


def load_config(name: str) -> dict:
    """bot/configs/<name>.yaml (or a path to a .yaml file), checked; adds `name`, `text` and `sha256`."""
    path = Path(name) if name.endswith((".yaml", ".yml")) else CONFIGS / f"{name}.yaml"
    text = path.read_text()
    cfg = yaml.safe_load(text)
    unknown = set(cfg) - CONFIG_KEYS
    if unknown:
        raise ValueError(f"{path}: unknown keys {sorted(unknown)}")
    if not cfg.get("model") or not cfg.get("steps"):
        raise ValueError(f"{path}: needs model and steps")
    if cfg.get("system_prompt") and cfg["system_prompt"] not in prompts.SYSTEM:
        raise ValueError(f"{path}: unknown system_prompt {cfg['system_prompt']}")
    for st in cfg["steps"]:
        (step_name, params), = st.items() if isinstance(st, dict) else [(st, {})]
        if step_name not in steps.STEPS:
            raise ValueError(f"{path}: unknown step {step_name}")
    return {**cfg, "name": path.stem, "text": text, "sha256": hashlib.sha256(text.encode()).hexdigest()}


def first_messages(question: Question, config: dict) -> list[ChatMessage]:
    """System prompt (if the config names one) and the question as one user message with its images."""
    content = [ContentText(text=question.text)] + [ContentImage(image=img) for img in question.images]
    system = prompts.system(config.get("system_prompt"), question)
    return ([ChatMessageSystem(content=system)] if system else []) + [ChatMessageUser(content=content)]


async def answer(question: Question, config: dict | str) -> BotState:
    """Run the config's steps on the question; the answer is `state.output.completion`, the steps' record `state.trace`."""
    if isinstance(config, str):
        config = load_config(config)
    state = BotState(question=question, config=config, messages=first_messages(question, config))
    for st in config["steps"]:
        (step_name, params), = st.items() if isinstance(st, dict) else [(st, {})]
        await steps.STEPS[step_name](state, **(params or {}))
    if state.output is None:
        raise ValueError(f"system {config['name']}: no step produced an answer")
    return state
