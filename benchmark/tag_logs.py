"""Add standard tags to Inspect run logs, derived from each log's own settings, so the viewer's table shows them.

Tags: benchmark version ("v1"), "web" / "no-web", "grader:<model>", and the scope: "full" (all items),
"sample-<n>" (--limit n) or "subset" (filters such as -T subjects=bv, or --sample-id); for answers through Claude Code
also "claude-code", "mcp:<name>" when the model had an MCP server (-M mcp=<url>), and "rag:<name>" for runs with the
former -T rag. "system:<name>" for bot systems (-T system=<name>, bot/configs/<name>.yaml); runs from before the bot
package get it where their prompts and model settings are those of the config (LEGACY_SYSTEMS, checked 2026-10-31:
all 100 prompts of each of those runs rebuilt by the bot, identical). Only missing tags are added; Inspect records
each change in the log (log_updates) with author, time and reason. New runs already get the first three from the
task; run this after every run for the scope.
Also warns when a system's config file changed after a run used it (configs are frozen once used).

Usage: uv run benchmark/tag_logs.py            # all logs in benchmark/logs
"""
import hashlib
import sys
from urllib.parse import urlparse
import yaml
from pathlib import Path

from inspect_ai.log import ProvenanceData, TagsEdit, edit_eval_log, read_eval_log, write_eval_log

LOGS = Path(__file__).resolve().parent / "logs"
CONFIGS = Path(__file__).resolve().parent.parent / "bot" / "configs"
FILTERS = ("subjects", "areas", "langs", "kinds", "papers")  # "areas" only in runs before 2026-10-23; "years" is a tag of its own


def legacy_system(log) -> str | None:
    """Bot system equivalent to a run made before -T system existed (Claude Code, exam prompt, no web)."""
    args, model_args = log.eval.task_args or {}, log.eval.model_args or {}
    if log.eval.model != "claudecode/opus" or args.get("web") or args.get("system"):
        return None
    if model_args == {"mcp": "https://mcp.opencaselaw.ch"} and not args.get("rag"):
        return "opus-opencaselaw-mcp"
    if model_args:
        return None
    if args.get("rag") == "past_exams" and args.get("rag_k", 5) == 5:
        return "opus-past-exams"
    return None if args.get("rag") else "opus-memory"


LEGACY_SYSTEMS = {"2026-10-23T10-20-27", "2026-10-30T11-08-27", "2026-10-30T22-49-48", "2026-10-30T22-50-28"}


def system_of(log, path: Path) -> str | None:
    if (log.eval.task_args or {}).get("system"):
        return Path(log.eval.task_args["system"]).stem
    return legacy_system(log) if path.name[:19] in LEGACY_SYSTEMS else None


def config_changed(log) -> str | None:
    used = (log.eval.metadata or {}).get("bot_system")
    if not used:
        return None
    path = CONFIGS / f"{used['name']}.yaml"
    if not path.exists():
        return f"config {path.name} is gone"
    if hashlib.sha256(path.read_bytes()).hexdigest() != used["sha256"]:
        return f"config {path.name} changed after this run (frozen once used: copy it to a new name instead)"
    return None


def config_model_args(log) -> dict:
    """model_args of the bot system the run used (web, mcp ... live there, not in the task args)."""
    used = (log.eval.metadata or {}).get("bot_system")
    path = CONFIGS / f"{used['name']}.yaml" if used else None
    return (yaml.safe_load(path.read_text()).get("model_args") or {}) if path and path.exists() else {}


def expected_tags(log, path: Path) -> list[str]:
    args = log.eval.task_args or {}
    version = args.get("version") or (log.eval.metadata or {}).get("benchmark_version") or "v0"
    grader = str(args.get("grader") or "default").split("/")[-1]
    limit = log.eval.config.limit
    if any(args.get(f) for f in FILTERS) or args.get("include_flagged") is False or log.eval.config.sample_id:
        scope = "subset"
    elif limit:
        scope = f"sample-{limit if isinstance(limit, int) else '-'.join(map(str, limit))}"
    else:
        scope = "full"
    model_args = {**config_model_args(log), **(log.eval.model_args or {})}
    web = args.get("web") or str(model_args.get("web")).lower() in ("1", "true", "yes")
    tags = [version, "web" if web else "no-web", f"grader:{grader}", scope]
    if log.eval.model.startswith("claudecode/"):
        tags.append("claude-code")
    if args.get("rag"):
        tags.append(f"rag:{args['rag']}")
    system = system_of(log, path)
    if system:
        tags.append(f"system:{system}")
    mcp = model_args.get("mcp")
    if mcp:
        tags.append("mcp:" + urlparse(mcp).hostname.removeprefix("mcp.").split(".")[0])
    return tags


def main():
    for path in sorted(LOGS.glob("*.eval")):
        log = read_eval_log(str(path))
        warning = config_changed(log)
        if warning:
            print(f"WARNING  {path.name}: {warning}")
        expected = expected_tags(log, path)
        missing = [t for t in expected if t not in (log.tags or [])]
        wrong = [t for t in ("web", "no-web") if t in (log.tags or []) and t not in expected]
        if not missing and not wrong:
            print(f"ok       {path.name}: {log.tags}")
            continue
        log = edit_eval_log(log, [TagsEdit(tags_add=missing, tags_remove=wrong)],
                            ProvenanceData(author="benchmark/tag_logs.py",
                                           reason="standard tags derived from the run's settings"))
        write_eval_log(log, str(path))
        print(f"tagged   {path.name}: +{missing} -{wrong}")


if __name__ == "__main__":
    main()
    sys.exit(0)
