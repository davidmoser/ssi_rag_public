"""Shared helpers for all collectors: polite HTTP, robots.txt, manifest, logging."""
import hashlib
import json
import re
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

import requests

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw"
TEXT = ROOT / "text"
FEAS_ITEMS = ROOT / "benchmark" / "feas_items"  # agent-written FEAS items and their logs, versioned (FEAS_ITEMS.md)
META = ROOT / "meta"
LOGS = ROOT / "logs"
MANIFEST = META / "manifest.jsonl"

# Set SSI_RAG_CONTACT (an email or URL) so site operators can reach you about your crawler.
USER_AGENT = f"SSI-RAG-corpus/0.1 (+{os.environ.get('SSI_RAG_CONTACT', 'contact not set')})"
MIN_INTERVAL = 1.1  # seconds between requests to the same host
# Hosts whose robots.txt the user explicitly allowed us to override (throttling and User-Agent still apply).
ROBOTS_OVERRIDE = {
    "www.pksbb.ch": "user permission 2026-10-16: robots.txt 'Disallow: *' blocks the whole site; public documents only",
}


def get_logger(source: str) -> logging.Logger:
    """Log to stdout and to logs/<source>.log (tail -f friendly)."""
    LOGS.mkdir(exist_ok=True)
    log = logging.getLogger(source)
    if not log.handlers:
        log.setLevel(logging.INFO)
        fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
        for h in (logging.StreamHandler(sys.stdout), logging.FileHandler(LOGS / f"{source}.log")):
            h.setFormatter(fmt)
            log.addHandler(h)
    return log


class Robots:
    """robots.txt per RFC 9309 (urllib.robotparser ignores the * and $ wildcards, e.g. treats 'Disallow: *' as
    blocking nothing; found 2026-10-16 on pksbb.ch). Group: the most specific matching user-agent token, else '*'.
    Rule: the longest matching pattern wins; on a tie Allow wins; no match = allowed."""

    def __init__(self, text: str):
        self.groups: list[tuple[list[str], list[tuple[bool, str]], float | None]] = []
        self.sitemaps: list[str] = []
        agents, rules, delay, in_rules = [], [], None, False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, val = (x.strip() for x in line.split(":", 1))
            key = key.lower()
            if key == "sitemap":
                self.sitemaps.append(val)
            elif key == "user-agent":
                if in_rules:
                    self.groups.append((agents, rules, delay))
                    agents, rules, delay, in_rules = [], [], None, False
                agents.append(val.lower())
            elif key in ("allow", "disallow"):
                in_rules = True
                if val:
                    rules.append((key == "allow", val))
            elif key == "crawl-delay":
                in_rules = True
                try:
                    delay = float(val)
                except ValueError:
                    pass
        if agents:
            self.groups.append((agents, rules, delay))

    def _group(self, ua: str):
        token = ua.split("/")[0].lower()
        named = [g for g in self.groups if any(a != "*" and a in token for a in g[0])]
        star = [g for g in self.groups if "*" in g[0]]
        chosen = named or star
        if not chosen:
            return [], None
        return [r for g in chosen for r in g[1]], next((g[2] for g in chosen if g[2] is not None), None)

    @staticmethod
    def _match(pattern: str, path: str) -> bool:
        rx = "".join(".*" if c == "*" else "$" if c == "$" and i == len(pattern) - 1 else re.escape(c)
                     for i, c in enumerate(pattern))
        return re.match(rx, path) is not None

    def can_fetch(self, ua: str, url: str) -> bool:
        u = urlsplit(url)
        path = unquote(u.path or "/") + (f"?{u.query}" if u.query else "")
        rules, _ = self._group(ua)
        best = None  # (length, allow)
        for allow, pat in rules:
            if self._match(unquote(pat), path):
                cand = (len(pat), allow)
                if best is None or cand[0] > best[0] or (cand[0] == best[0] and allow):
                    best = cand
        return True if best is None else best[1]

    def crawl_delay(self, ua: str) -> float | None:
        return self._group(ua)[1]

    def site_maps(self) -> list[str]:
        return self.sitemaps


class PoliteSession:
    """requests.Session with a User-Agent, per-host throttling and robots.txt checks."""

    def __init__(self):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = USER_AGENT
        self._last: dict[str, float] = {}
        self._robots: dict[str, Robots] = {}

    def _throttle(self, host: str):
        rp = self._robots.get(host)
        interval = max(MIN_INTERVAL, (rp.crawl_delay(USER_AGENT) or 0) if rp else 0)  # honour robots.txt Crawl-delay
        wait = self._last.get(host, 0) + interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last[host] = time.monotonic()

    def allowed(self, url: str, timeout: float = 30) -> bool:
        parts = urlsplit(url)
        host = parts.netloc
        if host not in self._robots:
            self._throttle(host)
            r = self.s.get(f"{parts.scheme}://{host}/robots.txt", timeout=timeout)
            # 4xx: no restrictions (RFC 9309 2.3.1.3); a non-robots body (HTML error page) parses to no rules
            self._robots[host] = Robots(r.text if r.status_code == 200 else "")
        ok = self._robots[host].can_fetch(USER_AGENT, url)
        if not ok and host in ROBOTS_OVERRIDE:
            get_logger("robots_override").info(f"{url} disallowed by robots.txt, fetched under override: {ROBOTS_OVERRIDE[host]}")
            return True
        return ok

    def request(self, method: str, url: str, retries: int = 4, **kw) -> requests.Response:
        if not self.allowed(url):
            raise PermissionError(f"robots.txt disallows {url}")
        host = urlsplit(url).netloc
        for attempt in range(retries):
            self._throttle(host)
            try:
                r = self.s.request(method, url, timeout=kw.pop("timeout", 120), **kw)
            except requests.RequestException:
                if attempt == retries - 1:
                    raise
                time.sleep(5 * 2**attempt)
                continue
            if r.status_code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(int(r.headers.get("Retry-After", 5 * 2**attempt)))
                continue
            return r
        return r

    def get(self, url: str, **kw) -> requests.Response:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw) -> requests.Response:
        return self.request("POST", url, **kw)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


MANIFEST_FIELDS = [
    "id", "source", "doc_type", "title", "lang", "url", "retrieved_at", "sha256",
    "path_raw", "path_text", "sr_number", "valid_from", "valid_to", "date_published",
    "licence_note", "parent_id",
]


class Manifest:
    """Append-only meta/manifest.jsonl. The last line for an id wins."""

    def __init__(self):
        META.mkdir(exist_ok=True)
        self.by_id: dict[str, dict] = {}
        if MANIFEST.exists():
            for line in MANIFEST.read_text().splitlines():
                if line.strip():
                    rec = json.loads(line)
                    self.by_id[rec["id"]] = rec

    def have(self, id_: str) -> bool:
        """True if the id is recorded and its raw file is on disk with the recorded sha256."""
        rec = self.by_id.get(id_)
        if not rec or not rec.get("path_raw"):
            return False
        p = ROOT / rec["path_raw"]
        return p.exists() and sha256_file(p) == rec["sha256"]

    def add(self, rec: dict):
        unknown = set(rec) - set(MANIFEST_FIELDS)
        if unknown:
            raise ValueError(f"unknown manifest fields: {unknown}")
        full = {k: rec.get(k) for k in MANIFEST_FIELDS}
        self.by_id[full["id"]] = full
        with open(MANIFEST, "a") as f:
            f.write(json.dumps(full, ensure_ascii=False) + "\n")
