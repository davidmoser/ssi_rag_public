"""Inspect model provider that answers through Claude Code (`claude -p`), billed to the Claude subscription.

Use as `--model claudecode/<model>` (e.g. claudecode/opus, claudecode/claude-opus-5-5). Every generate call runs one
isolated, non-interactive Claude Code session:
  - no built-in tools (`--tools ""`), no settings files, no session saved; no MCP servers unless `mcp` is given
  - in a fresh empty temporary folder, so nothing in the project can be read
  - with the task's system prompt instead of Claude Code's (`--system-prompt`; empty if the task gives none, e.g. the
    grader, so Claude Code's own instructions are left out; a short Agent SDK preamble remains)
  - text and images passed as one user message (`--input-format stream-json`)
  - ANTHROPIC_API_KEY removed from the environment, so the call uses the subscription login, not the API key
  - output limit CLAUDE_CODE_MAX_OUTPUT_TOKENS (default 64000)
Model args (-M): effort=<low|medium|high|xhigh|max> (default medium, the API default of Opus 5.5),
max_output_tokens=<n>, timeout=<seconds> (default 1800), mcp=<url> (one remote MCP server over HTTP, all its tools
allowed, e.g. -M mcp=https://mcp.opencaselaw.ch; the name for its tools is the host's first label after "mcp.", e.g.
mcp__opencaselaw__search), disallowed_tools=<names> (comma-separated tools of that server the model may not call,
e.g. attest_response), mcp_tools=<names> (comma-separated: connect through the local relay bot/mcp_relay.py, which
offers only these tools and passes back only the plain text of their results), web=true (Claude Code's own WebSearch
and WebFetch tools; WebFetch may not open the exam's sites EXAM_DOMAINS; WebSearch cannot block domains, so check
the recorded tool calls for them after a run). Tool calls are recorded in the output metadata (`tool_calls`: name, input, result length
and start), so the log shows what the model looked up, the usage of each API call within the answer (`calls`: input,
cache write, cache read and output tokens, in order) and the full transcript (`transcript`: every text, thinking,
tool call and tool result block in order, with the API call it belongs to).
Fails fast: with an MCP server, the answer is stopped (claude -p killed, RuntimeError, the sample counts as an error)
when the server is not connected or offers no tools at startup, or when a tool result reports that the remote server is unreachable
(the relay's UPSTREAM_UNREACHABLE). Claude Code itself would go on without tools.
Usage reports Claude Code's API-equivalent cost (`total_cost`); nothing is charged to the API key.
"""
import asyncio
import base64
import json
import mimetypes
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from inspect_ai.model import (ChatMessage, ChatMessageSystem, ContentImage, ContentText, GenerateConfig, ModelAPI,
                              ModelOutput, ModelUsage, modelapi)
from inspect_ai.tool import ToolChoice, ToolInfo


def _image_block(image: str) -> dict:
    if image.startswith("data:"):
        header, data = image.split(",", 1)
        media = header[5:].split(";")[0]
    else:
        data = base64.b64encode(Path(image).read_bytes()).decode()
        media = mimetypes.guess_type(image)[0] or "image/png"
    return {"type": "image", "source": {"type": "base64", "media_type": media, "data": data}}


def _content_blocks(content) -> list[dict]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    blocks = []
    for c in content:
        if isinstance(c, ContentText):
            blocks.append({"type": "text", "text": c.text})
        elif isinstance(c, ContentImage):
            blocks.append(_image_block(c.image))
        else:
            raise ValueError(f"claudecode provider: unsupported content type {c.type}")
    return blocks


# the relay (bot/mcp_relay.py) starts a tool result with this when the remote server cannot be reached
UNREACHABLE = "UPSTREAM_UNREACHABLE"


class _Stream:
    """What is read from Claude Code's stream-json output, event by event."""
    def __init__(self, mcp_name: str | None):
        self.mcp_name, self.result, self.abort = mcp_name, None, None
        self.tool_calls, self.by_id, self.calls, self.transcript = [], {}, {}, []
        self.raw = []  # raw stdout lines (for the debug dump when no result comes)

    def event(self, event: dict):
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init" and self.mcp_name:
            status = {m.get("name"): m.get("status") for m in event.get("mcp_servers") or []}
            tools = [t for t in event.get("tools") or [] if t.startswith(f"mcp__{self.mcp_name}__")]
            if status.get(self.mcp_name) != "connected" or not tools:
                self.abort = f"MCP server {self.mcp_name}: {status.get(self.mcp_name)}, {len(tools)} tools"
        elif kind == "result":
            self.result = event
        elif kind in ("assistant", "user"):
            msg = event.get("message") or {}
            if kind == "assistant" and msg.get("id") and msg.get("usage"):
                u = msg["usage"]  # repeated on every content block of the same API call
                self.calls[msg["id"]] = {"input": u.get("input_tokens"), "cache_write": u.get("cache_creation_input_tokens"),
                                         "cache_read": u.get("cache_read_input_tokens"), "output": u.get("output_tokens")}
            for block in msg.get("content") or []:
                if isinstance(block, dict):
                    self.block(block, msg.get("id"))

    def block(self, block: dict, call_id: str | None):
        kind = block.get("type")
        if kind == "text":
            self.transcript.append({"call": call_id, "type": "text", "text": block.get("text")})
        elif kind == "thinking":
            self.transcript.append({"call": call_id, "type": "thinking", "text": block.get("thinking")})
        elif kind == "tool_use":
            call = {"name": block.get("name"), "input": block.get("input")}
            self.tool_calls.append(call)
            self.by_id[block.get("id")] = call
            self.transcript.append({"call": call_id, "type": "tool_use", **call})
        elif kind == "tool_result":
            content = block.get("content")
            text = content if isinstance(content, str) else " ".join(
                c.get("text", "") for c in content or [] if isinstance(c, dict))
            self.transcript.append({"type": "tool_result", "is_error": bool(block.get("is_error")), "text": text})
            if block.get("tool_use_id") in self.by_id:
                self.by_id[block["tool_use_id"]].update(result_chars=len(text), result_start=text[:500],
                                                        is_error=bool(block.get("is_error")))
            if text.startswith(UNREACHABLE):
                self.abort = f"tool server unreachable during the answer: {text[:300]}"


# The exam's own sites (official solutions), never fetched in web runs; same list as benchmark/ssi_rag_eval.py.
NO_RESULT_TRIES = 3
EXAM_DOMAINS = ("feas-fias-svs.ch", "examen.portail-ais.ch")

class ClaudeCodeAPI(ModelAPI):
    def __init__(self, model_name: str, base_url: str | None = None, api_key: str | None = None,
                 config: GenerateConfig = GenerateConfig(), effort: str = "medium", max_output_tokens: int = 64000,
                 timeout: int = 1800, mcp: str | None = None, disallowed_tools: str = "", mcp_tools: str = "",
                 web: bool | str = False, **model_args) -> None:
        super().__init__(model_name=model_name, base_url=base_url, api_key=api_key, config=config)
        self.effort, self.max_output_tokens, self.timeout = effort, int(max_output_tokens), int(timeout)
        self.mcp_url = mcp
        self.mcp_name = urlparse(mcp).hostname.removeprefix("mcp.").split(".")[0] if mcp else None
        self.disallowed = [t.strip() for t in disallowed_tools.split(",") if t.strip()]
        self.mcp_tools = ",".join(t.strip() for t in mcp_tools.split(",") if t.strip())
        self.web = str(web).lower() in ("1", "true", "yes")

    @staticmethod
    async def _read(proc, state: "_Stream"):
        """Read events as they come; stop at once when the tools fail (the caller kills the process)."""
        async for line in proc.stdout:
            state.raw.append(line[:3000])
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            state.event(event)
            if state.abort:
                return

    @staticmethod
    def _dump(message: str, state: "_Stream"):
        """Debugging (SSI_CC_DEBUG_DIR set): keep the start of the prompt and the raw stream of a call without result."""
        if os.environ.get("SSI_CC_DEBUG_DIR"):
            d = Path(os.environ["SSI_CC_DEBUG_DIR"])
            d.mkdir(parents=True, exist_ok=True)
            (d / f"noresult_{os.getpid()}_{id(state)}.txt").write_bytes(
                message.encode()[:5000] + b"\n=====\n" + b"".join(state.raw[-50:]))

    def max_connections(self) -> int:
        return 30  # bounded number of Claude Code processes; override with --max-connections

    async def generate(self, input: list[ChatMessage], tools: list[ToolInfo], tool_choice: ToolChoice,
                       config: GenerateConfig) -> ModelOutput:
        if tools:
            raise ValueError("claudecode provider does not support tools (the benchmark runs without them)")
        system = "\n\n".join(m.text for m in input if isinstance(m, ChatMessageSystem))
        blocks = [b for m in input if m.role == "user" for b in _content_blocks(m.content)]
        if any(m.role == "assistant" for m in input):
            raise ValueError("claudecode provider supports single-turn prompts only")
        message = json.dumps({"type": "user", "message": {"role": "user", "content": blocks}})
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
        env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = str(self.max_output_tokens)
        # no telemetry, error reporting or update checks: 2 instead of ~11 TCP connections per call; with many parallel
        # calls the extra connections filled the home router's NAT table and new connections stalled for minutes
        env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
        args = ["claude", "-p", "--model", self.model_name, "--effort", self.effort,
                "--tools", "WebSearch,WebFetch" if self.web else "",
                "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence",
                "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                "--system-prompt", system]
        with tempfile.TemporaryDirectory(prefix="ssi-rag-cc-") as cwd:
            if self.mcp_url:
                config_file = Path(cwd) / "mcp.json"
                server = {"type": "stdio", "command": sys.executable,
                          "args": [str(Path(__file__).resolve().parent / "mcp_relay.py"), self.mcp_url, self.mcp_tools]} \
                    if self.mcp_tools else {"type": "http", "url": self.mcp_url}
                config_file.write_text(json.dumps({"mcpServers": {self.mcp_name: server}}))
                args += ["--mcp-config", str(config_file), "--allowedTools", f"mcp__{self.mcp_name}"]
                if self.disallowed:
                    args += ["--disallowedTools", ",".join(f"mcp__{self.mcp_name}__{t}" for t in self.disallowed)]
            if self.web:
                args += ["--allowedTools", "WebSearch,WebFetch", "--disallowedTools",
                         ",".join(f"WebFetch(domain:{d})" for host in EXAM_DOMAINS for d in (host, f"www.{host}"))]
            # Claude Code 2.1.316 sometimes ends with exit 0 after its thinking, without the answer text and without
            # the result event (about 1 call in 90 on 2026-11-19); such a call is repeated, up to NO_RESULT_TRIES times
            no_result = 0
            while True:
                proc = await asyncio.create_subprocess_exec(*args, cwd=cwd, env=env, stdin=asyncio.subprocess.PIPE,
                                                            stdout=asyncio.subprocess.PIPE,
                                                            stderr=asyncio.subprocess.PIPE, limit=2**26)
                stderr = asyncio.create_task(proc.stderr.read())
                proc.stdin.write(message.encode() + b"\n")
                await proc.stdin.drain()
                proc.stdin.close()
                state = _Stream(self.mcp_name)
                try:
                    await asyncio.wait_for(self._read(proc, state), self.timeout)
                except asyncio.TimeoutError:
                    state.abort = f"claude -p timed out after {self.timeout}s"
                if state.abort:
                    proc.kill()
                    await proc.wait()
                    raise RuntimeError(state.abort)
                await proc.wait()
                err = await stderr
                if state.result is not None or no_result + 1 >= NO_RESULT_TRIES:
                    break
                no_result += 1
                self._dump(message, state)
        result, tool_calls, calls = state.result, state.tool_calls, state.calls
        if result is None:
            self._dump(message, state)
            raise RuntimeError(f"claude -p gave no result (exit {proc.returncode}): {err.decode(errors='replace')[-500:]}")
        if result.get("is_error"):
            raise RuntimeError(f"claude -p error: {result.get('result')}")
        u = result.get("usage") or {}
        usage = ModelUsage(input_tokens=u.get("input_tokens", 0), output_tokens=u.get("output_tokens", 0),
                           input_tokens_cache_write=u.get("cache_creation_input_tokens"),
                           input_tokens_cache_read=u.get("cache_read_input_tokens"),
                           reasoning_tokens=(u.get("output_tokens_details") or {}).get("thinking_tokens"),
                           total_cost=result.get("total_cost_usd"))
        usage.total_tokens = (usage.input_tokens + usage.output_tokens + (usage.input_tokens_cache_write or 0)
                              + (usage.input_tokens_cache_read or 0))
        stop = {"end_turn": "stop", "max_tokens": "max_tokens", "stop_sequence": "stop"}.get(
            result.get("stop_reason"), "unknown")
        output = ModelOutput.from_content(model=self.model_name, content=result.get("result") or "", stop_reason=stop)
        output.usage = usage
        output.metadata = {"claude_code": {k: result.get(k) for k in ("session_id", "num_turns", "duration_ms",
                                                                         "total_cost_usd", "modelUsage")},
                           "tool_calls": tool_calls, "calls": list(calls.values()), "transcript": state.transcript,
                           "no_result_retries": no_result}
        return output


@modelapi(name="claudecode")
def claudecode():
    return ClaudeCodeAPI
