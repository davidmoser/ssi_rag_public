"""Look at a fund web page through PoliteSession (for Claude doing a fund lookup): status, final URL, links.

Prints one line per link: [FILE] or [page], link text, URL. Also finds .pdf URLs embedded in scripts/JSON.
For a sitemap (.xml) it prints the <loc> URLs.

Usage: uv run collectors/fund_peek.py <url> [--grep REGEX] [--files]
"""
import html
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

sys.path.insert(0, str(Path(__file__).parent))
from common import PoliteSession

FILE = re.compile(r"(?i)\.(pdf|docx?|xlsx?)(\?|#|$)|/download|download_file|/media/\d+/")


def main(url: str, grep: str | None, files_only: bool):
    http = PoliteSession()
    r = http.get(url, timeout=60)
    print(f"# {r.status_code} {r.url} {r.headers.get('Content-Type')} {len(r.content)} bytes")
    if "<loc>" in r.text[:5000] or url.endswith(".xml"):
        for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", r.text):
            if not grep or re.search(grep, loc, re.I):
                print(loc)
        return
    if m := re.search(r"<title[^>]*>(.*?)</title>", r.text, re.S | re.I):
        print("# title:", html.unescape(re.sub(r"\s+", " ", m.group(1))).strip())
    seen = set()
    out = []
    for m in re.finditer(r'<a\b[^>]*?href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', r.text, re.S | re.I):
        u = urljoin(r.url, html.unescape(m.group(1)).strip())
        t = html.unescape(re.sub(r"<[^>]+>|\s+", " ", m.group(2))).replace("\xad", "").strip()
        if u not in seen:
            seen.add(u)
            out.append((u, t))
    for m in re.finditer(r'(https?:(?:\\?/){2}[^"\'\s<>()]+?\.pdf|(?<=["\'])/[^"\'\s<>()]+?\.pdf)', r.text, re.I):
        u = urljoin(r.url, m.group(1).replace("\\/", "/"))
        if u not in seen:
            seen.add(u)
            out.append((u, "(embedded)"))
    for u, t in out:
        is_file = bool(FILE.search(u))
        if files_only and not is_file:
            continue
        if grep and not re.search(grep, f"{t} {u}", re.I):
            continue
        print(f"{'[FILE]' if is_file else '[page]'} {t[:100]} | {u}")


if __name__ == "__main__":
    a = sys.argv[1:]
    g = a[a.index("--grep") + 1] if "--grep" in a else None
    main(a[0], g, "--files" in a)
