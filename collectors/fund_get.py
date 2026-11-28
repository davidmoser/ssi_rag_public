"""Download one fund document through PoliteSession into raw/fund_docs/<fund>/<lang>/ and append it to the manifest.

Idempotent: skips the file if its id is already in the manifest with the file on disk (same sha256).
The id is fund_docs:<fund>/<lang>/<url host+path>, so the same URL is never downloaded twice.
Logs to logs/fund_docs.log.

Usage: uv run collectors/fund_get.py <fund_id> <lang> <fund_regulation|fund_report> <url> [title] [--valid-from YYYY-MM-DD]
"""
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

import yaml

sys.path.insert(0, str(Path(__file__).parent))
from common import META, RAW, ROOT, Manifest, PoliteSession, get_logger, now_iso, sha256_bytes

SOURCE = "fund_docs"
DEFAULT_LICENCE = "Fund website; reuse terms not checked. INTERNAL USE ONLY, do not republish."
log = get_logger(SOURCE)


def ext_of(content: bytes, ctype: str) -> str | None:
    if content.lstrip()[:4] == b"%PDF":  # some servers prepend whitespace (BVK generated leaflets); file kept as served
        return ".pdf"
    if content[:2] == b"PK":
        return ".docx" if "word" in ctype else ".xlsx" if "sheet" in ctype else ".zip"
    if content[:4] == b"\xd0\xcf\x11\xe0":
        return ".doc"
    return None


def main(fund: str, lang: str, doc_type: str, url: str, title: str | None, valid_from: str | None):
    assert doc_type in ("fund_regulation", "fund_report"), doc_type
    funds = {f["id"]: f for f in yaml.safe_load((META / "pension_funds.yaml").read_text())["funds"]}
    f = funds.get(fund, {"name": fund})
    u = urlsplit(url)
    key = re.sub(r"[^\w.\-]+", "_", unquote(u.netloc + u.path + ("_" + u.query if u.query else "")))[-120:]
    rid = f"{SOURCE}:{fund}/{lang}/{key}"
    manifest = Manifest()
    if manifest.have(rid):
        print(f"skip (have) {rid}")
        return
    resp = PoliteSession().get(url)
    resp.raise_for_status()
    ext = ext_of(resp.content, resp.headers.get("Content-Type", ""))
    if not ext:
        log.error(f"{fund} {lang} not a document ({resp.headers.get('Content-Type')}): {url}")
        sys.exit(f"not a document: {resp.headers.get('Content-Type')} {resp.url}")
    title = title or unquote(u.path.rstrip("/").rsplit("/", 1)[-1])
    name = re.sub(r"[^\w.\-]+", "_", title)[:90] + "_" + sha256_bytes(url.encode())[:8] + ext
    path = RAW / SOURCE / fund / lang / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(resp.content)
    manifest.add({
        "id": rid, "source": SOURCE, "doc_type": doc_type, "title": f"{f['name']} | {title}", "lang": lang,
        "url": url, "retrieved_at": now_iso(), "sha256": sha256_bytes(resp.content),
        "path_raw": str(path.relative_to(ROOT)), "path_text": None, "sr_number": None,
        "valid_from": valid_from, "valid_to": None, "date_published": None,
        "licence_note": f.get("licence", DEFAULT_LICENCE), "parent_id": f"{SOURCE}:{fund}",
    })
    log.info(f"{fund} {lang} {doc_type} {len(resp.content) / 1e3:.0f} kB {title[:80]}")
    print(f"ok {path.relative_to(ROOT)} {len(resp.content) / 1e3:.0f} kB")


if __name__ == "__main__":
    a = sys.argv[1:]
    vf = None
    if "--valid-from" in a:
        i = a.index("--valid-from")
        vf = a[i + 1]
        del a[i:i + 2]
    main(a[0], a[1], a[2], a[3], a[4] if len(a) > 4 else None, vf)
