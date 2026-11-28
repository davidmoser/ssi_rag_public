"""Local MCP relay (stdio) in front of a remote MCP server: offers only the named tools and passes back only the
plain text of each result.

Why: Claude Code sends the descriptions of every tool a server offers with each question (opencaselaw: 42 tools,
~26,000 tokens) and passes on the server's structured JSON result, which repeats the text (Art. 66 LAA: 14,300
characters instead of 5,300). The relay offers only the tools a system needs, returns the result's text content
without the server's closing notice, and so cuts the tokens per question without changing what the model can read.

All requests go through PoliteSession (collectors/common.py). Every answer starts its own relay, so a lock file
spaces the requests of all relays to at most 1 per second per host (each request reserves its slot; the lock is not
held while waiting for the server).
Fails fast: requests time out after 15 s with one retry. If the server cannot be reached (network error, HTTP 429 or
5xx), a tool call returns a result starting with UPSTREAM_UNREACHABLE (the claudecode provider then stops the
answer). The tool list is cached for a day (text/mcp_cache/<host>_tools.json), so a relay starts without network
requests (spaced requests of several parallel relays took longer than Claude Code waits for a server). Without a fresh
cache it lists the server's tools before answering the handshake and exits if that fails, so Claude Code reports the
server as not connected. Each call is logged to logs/mcp_relay.log
(tool, arguments, characters of the structured result and of the text passed on).

Started by the claudecode provider (bot/claude_code_model.py) when a config gives mcp_tools:
  python bot/mcp_relay.py <server url> <tool,tool,...>
"""
import fcntl
import json
import logging
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collectors"))
from common import LOGS, MIN_INTERVAL, TEXT, PoliteSession  # noqa: E402

LOCK = LOGS / ".mcp_relay.lock"
CACHE_DAYS = 1
TIMEOUT, RETRIES = 15, 2  # seconds per request, attempts
UNREACHABLE = "UPSTREAM_UNREACHABLE"  # checked by bot/claude_code_model.py
NOTICE = "\n---\n"  # opencaselaw ends each text result with "---" and a notice about the platform
log = logging.getLogger("mcp_relay")  # file only: stdout is the MCP channel
log.setLevel(logging.INFO)
_handler = logging.FileHandler(LOGS / "mcp_relay.log")
_handler.setFormatter(logging.Formatter("%(asctime)s %(process)d %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S"))
log.addHandler(_handler)


class Unreachable(Exception):
    pass


def reserve_slot():
    """Wait for this relay's turn: at most one request per MIN_INTERVAL across all relay processes."""
    with open(LOCK, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        slot = max(time.time(), float(f.read() or 0) + MIN_INTERVAL)
        f.seek(0); f.truncate(); f.write(str(slot))
    time.sleep(max(0.0, slot - time.time()))


class Upstream:
    def __init__(self, url: str):
        self.url, self.session, self.headers, self.next_id = url, PoliteSession(), {
            "Accept": "application/json, text/event-stream", "Content-Type": "application/json"}, 1
        self.ready = False

    def _post(self, body: dict) -> dict | None:
        try:
            if urlsplit(self.url).netloc not in self.session._robots:
                reserve_slot()
                if not self.session.allowed(self.url, timeout=TIMEOUT):  # robots.txt, fetched once per relay
                    raise PermissionError(f"robots.txt disallows {self.url}")
            reserve_slot()
            r = self.session.post(self.url, headers=self.headers, json=body, timeout=TIMEOUT, retries=RETRIES)
        except requests.RequestException as e:
            raise Unreachable(f"{type(e).__name__}: {e}") from e
        if r.status_code == 429 or r.status_code >= 500:
            raise Unreachable(f"HTTP {r.status_code}")
        r.encoding = "utf-8"
        if "id" not in body:
            return None
        sid = r.headers.get("mcp-session-id")
        if sid:
            self.headers["mcp-session-id"] = sid
        text = r.text
        if "text/event-stream" in r.headers.get("content-type", ""):
            text = next(line[5:] for line in text.splitlines() if line.startswith("data:") and '"id"' in line)
        reply = json.loads(text)
        if "error" in reply:
            raise RuntimeError(reply["error"])
        return reply["result"]

    def request(self, method: str, params: dict) -> dict:
        if not self.ready:
            self._post({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {
                "protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "ssi-rag-relay", "version": "0.1"}}})
            self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
            self.ready = True
        self.next_id += 1
        return self._post({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params})


def server_tools(upstream: Upstream) -> list[dict]:
    """The server's tool list, from the cache if it is less than CACHE_DAYS old."""
    cache = TEXT / "mcp_cache" / f"{urlsplit(upstream.url).netloc}_tools.json"
    if cache.exists() and time.time() - cache.stat().st_mtime < CACHE_DAYS * 86400:
        return json.loads(cache.read_text())
    tools = upstream.request("tools/list", {})["tools"]
    body = json.dumps(tools, ensure_ascii=False)
    json.loads(body)
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_suffix(f".{time.time_ns()}.tmp")  # parallel relays: write whole files only
    tmp.write_text(body)
    tmp.replace(cache)
    return tools


def slim(result: dict) -> dict:
    texts = [c["text"].split(NOTICE)[0].rstrip() for c in result.get("content") or [] if c.get("type") == "text"]
    return {"content": [{"type": "text", "text": "\n\n".join(texts)}], "isError": bool(result.get("isError"))}


def main():
    url, tools = sys.argv[1], set(sys.argv[2].split(","))
    upstream = Upstream(url)
    host = urlsplit(url).netloc
    for line in sys.stdin:
        if not line.strip():
            continue
        msg = json.loads(line)
        method, mid = msg.get("method"), msg.get("id")
        if mid is None:
            continue  # notifications
        try:
            if method == "initialize":
                try:  # reach the server now, so an outage shows as "not connected" at startup
                    offered = [t for t in server_tools(upstream) if t["name"] in tools]
                except Exception as e:
                    log.error(f"server unreachable at startup, relay exits: {e}")
                    sys.exit(1)
                result = {"protocolVersion": msg["params"].get("protocolVersion", "2025-03-26"),
                          "capabilities": {"tools": {}}, "serverInfo": {"name": f"relay:{host}", "version": "0.1"}}
            elif method == "tools/list":
                result = {"tools": offered}
            elif method == "tools/call":
                name = msg["params"]["name"]
                if name not in tools:
                    raise ValueError(f"tool {name} not offered")
                full = upstream.request("tools/call", msg["params"])
                result = slim(full)
                log.info(f"{name} {json.dumps(msg['params'].get('arguments'), ensure_ascii=False)} "
                         f"structured {len(json.dumps(full.get('structuredContent') or {}, ensure_ascii=False))} "
                         f"text {len(result['content'][0]['text'])}")
            elif method == "ping":
                result = {}
            else:
                reply = {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}}
                print(json.dumps(reply), flush=True)
                continue
            reply = {"jsonrpc": "2.0", "id": mid, "result": result}
        except Unreachable as e:  # the provider stops the answer on this marker
            log.error(f"{method} failed, server unreachable: {e}")
            reply = {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": f"{UNREACHABLE}: {e}"}],
                                                             "isError": True}}
        except Exception as e:  # e.g. bad arguments: reported to the model as a tool error
            log.warning(f"{method} failed: {e}")
            reply = {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": f"error: {e}"}],
                                                             "isError": True}} if method == "tools/call" else \
                {"jsonrpc": "2.0", "id": mid, "error": {"code": -32000, "message": str(e)}}
        print(json.dumps(reply, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
