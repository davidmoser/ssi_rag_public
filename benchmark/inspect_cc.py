"""Inspect's command line with the claudecode/<model> provider loaded (answers via Claude Code, see
bot/claude_code_model.py).

Inspect resolves the model before it reads the task file, so the provider must be registered first.
Usage: uv run benchmark/inspect_cc.py eval benchmark/ssi_rag_eval.py --model claudecode/opus ...   (same options as
`inspect eval`)

Inspect's adaptive concurrency (on by default) ignores the provider's limit and runs 20 to 100 model calls at once,
each one a Claude Code process. So eval and eval-retry get `--max-connections 30` unless given: at most 30 answers
and 30 gradings at a time (one pool per model). The pool is in this process, so it holds only within one run.
Raised from 3 on 2026-11-02 (user): 3 was set while runs used the opencaselaw relay; parallel answers cost the same
session usage, only faster. Give --max-connections 3 for runs with an MCP server.
Raised to 30 on 2026-11-12: 433 German Haiku RAG items took 33 min at 10, 22 at 30, 25 at 60 (no errors).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot import claude_code_model  # noqa: E402,F401
from inspect_ai._cli.main import main  # noqa: E402

MAX_CONNECTIONS = "30"  # keeps the number of Claude Code processes bounded; same value as ClaudeCodeAPI.max_connections()

if __name__ == "__main__":
    if sys.argv[1:2] in (["eval"], ["eval-retry"]) and not any(a.startswith("--max-connections") for a in sys.argv):
        sys.argv += ["--max-connections", MAX_CONNECTIONS]
    main()
