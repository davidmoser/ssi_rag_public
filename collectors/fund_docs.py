"""Phase 5: pension fund regulations, plan documents, cost and organisational rules, and annual reports / statistics,
from each fund's own website.

The fund list is meta/pension_funds.yaml (also the per-fund inventory: basic figures, collected, missing). For each fund
with `pages`, every page is scanned for file links matching the fund's `link` regex (and `include`, if set, on the link
text; `skip` excludes). The link text becomes the title; a date or year in it gives valid_from (<year>-01-01 if only a
year). Annual reports (REPORT regex on the title) get doc_type fund_report, everything else fund_regulation.
All versions listed on the pages are collected. Text: collectors/guidance_parse.py fund_docs.

Funds with a `website` but no `pages` are discovered automatically: start at the website (and `start` URLs), add the
sitemap pages, and follow links within `scope` (URL prefix, default the website) whose URL or link text looks like a
document page (PAGE_KW), up to depth 2 and MAX_PAGES pages. On every page, file links whose title or file name looks
like a regulation, plan document or annual report (DOC_KW) and not like a form (FORM) are planned. Language from the
URL path (/de/, /fr/, /it/), else the fund's `lang` (default de); English pages are skipped.

Usage:
    uv run collectors/fund_docs.py plan [fund_id ...]   # -> meta/fund_docs_plan.jsonl
    uv run collectors/fund_docs.py fetch [fund_id ...]  # stops after MAX_FETCH_BYTES per run
"""
import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

import yaml

sys.path.insert(0, str(Path(__file__).parent))
from common import META, RAW, ROOT, Manifest, PoliteSession, get_logger, now_iso, sha256_bytes

SOURCE = "fund_docs"
PLAN = META / "fund_docs_plan.jsonl"
FUNDS = META / "pension_funds.yaml"
REPORT = re.compile(r"(?i)jahresbericht|gesch(ä|ae)ftsbericht|jahresrechnung|rapport (de gestion|annuel)|comptes annuels|"
                    r"rapporto (annuale|d.esercizio|di gestione)|conto annuale|kennzahlen|chiffres.cl")
PAGE_KW = re.compile(r"(?i)regl|règl|regol|download|dokument|document|publi|bericht|rapport|zahlen|fakten|chiffres|cifre|"
                     r"grundlag|rechtlich|juridi|giuridi|basi|bases|statut|archiv|medien|médias|media|finanz|financ|"
                     r"über.uns|ueber.uns|a.propos|chi.siamo|organisation|portr|stiftung|fondation|fondazione|vorsorgeplan|"
                     r"plan|versicherte|assur|leistung|prestation|information")
DOC_KW = re.compile(r"(?i)regl|règl|regol|statut|urkunde|acte de fondation|atto di fondazione|jahresbericht|geschäftsbericht|"
                    r"geschaeftsbericht|jahresrechnung|rapport|rapporto|comptes|conto annuale|bilanz|bilan|kennzahl|chiffres|"
                    r"cifre|vorsorgeplan|\\bplans?\\b|\\bpiano\\b|anhang|annexe|allegato|kosten|frais|costi|organisation|"
                    r"anlagereglement|anlagerichtlinie|placement|investiment|teilliquidation|liquidation partielle|liquidazione parziale|rückstellung|rueckstellung|"
                    r"provision|accantonament|bestimmung|dispositions|disposizion|tarif|wahlpl|merkblatt|aide-mémoire|"
                    r"promemoria|leistungs|prestations")
FORM = re.compile(r"(?i)formul|modulo|antrag|demande|richiesta|vollmacht|procuration|procura|anmeldung|annonce|notifica|"
                  r"meldeformular|mutation|checkliste|newsletter|magazin|medienmitteilung|communiqué|comunicato|präsentation|"
                  r"praesentation|video|einzahlungsschein|bulletin de versement|offerte|offre|lohnausweis|bestellung")
FILE = re.compile(r"(?i)\.(pdf|docx?|xlsx?)(\?|#|$)|/download|download_file|/dam/.*\.pdf|/media/\d+/")
GENERIC = re.compile(r"(?i)^(pdf|download|herunterladen|télécharger|scaricare|öffnen|ouvrir|apri|mehr|plus|more|\d+ ?[kmg]b|"
                     r"pdf,? \d.*|.*\b(generieren|herunterladen|download|télécharger|telecharger|scaricare|hier|ici|qui))$")
STRONG = re.compile(r"(?i)download|dokument|document|regl|règl|regol|bericht|rapport|publi|grundlag|rechtlich|basi|bases")
DOCPATH = re.compile(r"(?i)/(dokumente?|documents?|documenti|downloads?|files?|media|medien|dam|assets?|publikationen|"
                     r"publications|getmedia|fileadmin|uploads?)/")
MAX_PAGES = 80         # pages per fund in its main language
MAX_PAGES_OTHER = 40   # pages per fund in each other language (de/fr/it)
MAX_PAGES_SLOW = 40    # pages per language on sites with a robots.txt Crawl-delay >= 5 s
MAX_HEAD = 150
MAX_FETCH_BYTES = 4.5e9
DEFAULT_LICENCE = "Fund website; reuse terms not checked. INTERNAL USE ONLY, do not republish."
DATE = re.compile(r"(\d{1,2})\.\s?(\d{1,2})\.\s?((?:19|20)\d\d)")
YEAR = re.compile(r"\b((?:19|20)\d\d)\b")
log = get_logger(SOURCE)
http = PoliteSession()


def load_funds(ids: list[str]) -> list[dict]:
    funds = yaml.safe_load(FUNDS.read_text())["funds"]
    return [f for f in funds if (f.get("pages") or f.get("website")) and (not ids or f["id"] in ids)]


def lang_of(url: str, default: str) -> str:
    m = re.search(r"/(de|fr|it|en)(?:[/_-]|$)|[?&](?:lang|language|L)=(de|fr|it|en)\b", urlsplit(url).path + "?" + urlsplit(url).query)
    return (m.group(1) or m.group(2)) if m else default


def links(page_url: str, text: str):
    """(url, link text): <a> links, href on any other tag (web components), and any .pdf URL in the source (e.g. JSON)."""
    seen = set()
    for m in re.finditer(r'<a\b[^>]*?href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', text, re.S | re.I):
        u = urljoin(page_url, html.unescape(m.group(1)).strip())
        seen.add(u)
        yield u, html.unescape(re.sub(r"<[^>]+>|\s+", " ", m.group(2))).replace("\xad", "").replace("&shy;", "").strip()
    for m in re.finditer(r'<([a-z][\w-]*)\b[^>]*?\bhref=["\']([^"\'#]+)["\'][^>]*>', text, re.I):
        u = urljoin(page_url, html.unescape(m.group(2)).strip())
        if m.group(1).lower() not in ("a", "link") and u not in seen:
            seen.add(u)
            label = re.search(r'\b(?:label|title|text|aria-label)=["\']([^"\']+)', m.group(0))
            yield u, html.unescape(label.group(1)) if label else ""
    for m in re.finditer(r'(https?:(?:\\?/){2}[^"\'\s<>()]+?\.pdf|(?<=["\'])/[^"\'\s<>()]+?\.pdf)(?=[?#"\'\\])', text, re.I):
        u = urljoin(page_url, m.group(1).replace("\\/", "/"))
        if u not in seen:
            seen.add(u)
            yield u, ""


def sitemap_urls(website: str, scope: str) -> list[str]:
    host = urlsplit(website)
    http.allowed(website)
    rp = http._robots.get(host.netloc)
    maps = list((rp.site_maps() if rp else None) or []) or [f"{host.scheme}://{host.netloc}/sitemap.xml"]
    out, seen = [], set()
    while maps and len(seen) < 15:
        sm = maps.pop(0)
        if sm in seen:
            continue
        seen.add(sm)
        try:
            r = http.get(sm, timeout=60)
        except Exception:
            continue
        if r.status_code != 200 or "<loc>" not in r.text:
            continue
        for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", r.text):
            loc = html.unescape(loc)
            if re.search(r"\.xml(\.gz)?$", loc):
                maps.append(loc)
            elif loc.startswith(scope):
                out.append(loc)
    return out


def in_scope(url: str, scope: str) -> bool:
    a, b = urlsplit(url), urlsplit(scope)
    return (a.netloc.removeprefix("www.") == b.netloc.removeprefix("www.")
            and (a.path.rstrip("/") + "/").startswith(b.path.rstrip("/") + "/" if b.path.strip("/") else "/"))


def discover(f: dict) -> list[dict]:
    """Crawl the fund's website for document pages and plan the file links found on them."""
    website, default_lang = f["website"], f.get("lang", "de")
    try:  # follow redirects (www.x.ch -> x.ch) so the scope matches the links on the pages
        website = http.get(website, timeout=60).url
    except Exception as e:
        log.error(f"{f['id']}: website {website} not reachable: {type(e).__name__}: {e}")
        return []
    scope = f.get("scope") or f"{urlsplit(website).scheme}://{urlsplit(website).netloc}"  # default: the whole host
    sm = [u for u in sitemap_urls(website, "") if in_scope(u, scope)]
    queue = [(u, 0, "") for u in [website] + f.get("start", [])]
    queue += [(u, 1, "") for u in sm if PAGE_KW.search(urlsplit(u).path) and not FILE.search(u)]
    log.info(f"{f['id']}: sitemap {len(sm)} URLs in scope, {len(queue)} pages queued")
    seen_pages, seen_files, rows, pages_with_files = set(), set(), [], 0
    head_cache: dict[str, bool] = {}

    def is_file(link: str, text: str) -> bool:
        """File by URL pattern, or (document keyword + document-like path) confirmed by the response Content-Type."""
        if FILE.search(link):
            return True
        if not (DOCPATH.search(urlsplit(link).path) and DOC_KW.search(text + " " + link)) or len(head_cache) >= MAX_HEAD:
            return head_cache.get(link, False)
        if link not in head_cache:
            try:
                h = http.get(link, stream=True, timeout=60)  # GET with headers only: some sites refuse HEAD (PUBLICA: 403)
                head_cache[link] = bool(re.search(r"pdf|octet-stream|msword|officedocument|ms-excel", h.headers.get("Content-Type", "")))
                h.close()
            except Exception:
                head_cache[link] = False
        return head_cache[link]

    per_lang: dict[str, int] = {}
    rp = http._robots.get(urlsplit(website).netloc)
    slow = bool(rp and (rp.crawl_delay("*") or 0) >= 5)  # robots.txt Crawl-delay >= 5 s: smaller page budget
    while queue:
        # breadth first; document-like pages (by URL path and link text, never the host) first
        queue.sort(key=lambda q: (q[1], not STRONG.search(urlsplit(q[0]).path + " " + q[2])))
        url, depth, _ = queue.pop(0)
        url = url.split("#")[0]
        page_lang = lang_of(url, default_lang)
        budget = (MAX_PAGES if page_lang == default_lang else MAX_PAGES_OTHER) if not slow else MAX_PAGES_SLOW
        if url in seen_pages or page_lang == "en" or per_lang.get(page_lang, 0) >= budget:
            continue
        seen_pages.add(url)
        per_lang[page_lang] = per_lang.get(page_lang, 0) + 1
        try:
            r = http.get(url, timeout=60)
        except Exception as e:
            log.error(f"{f['id']} page {url}: {e}")
            continue
        if r.status_code != 200 or "html" not in r.headers.get("Content-Type", ""):
            if r.status_code != 200:
                log.error(f"{f['id']} page {url}: HTTP {r.status_code}")
            continue
        n = 0
        for link, text in links(url, r.text):
            name = unquote(urlsplit(link).path.rstrip("/").rsplit("/", 1)[-1])
            if is_file(link, text):
                title = text if not GENERIC.match(text) else name
                if link in seen_files or not DOC_KW.search(f"{text} {name}") or FORM.search(f"{text} {name}"):
                    continue
                lang = lang_of(link, lang_of(url, default_lang))
                if lang == "en":
                    continue
                seen_files.add(link)
                n += 1
                key = re.sub(r"[^\w.\-]+", "_", unquote(urlsplit(link).netloc + urlsplit(link).path
                                                          + ("_" + urlsplit(link).query if urlsplit(link).query else "")))[-120:]
                rows.append({"id": f"{SOURCE}:{f['id']}/{lang}/{key}", "fund": f["id"], "fund_name": f["name"], "lang": lang,
                             "title": title[:200], "page": url, "url": link, "valid_from": valid_from(title + " " + name),
                             "doc_type": "fund_report" if REPORT.search(title + " " + name) else "fund_regulation"})
            elif depth == 0 and in_scope(link, scope) and re.fullmatch(r"/(de|fr|it)(/|\.html?)?", urlsplit(link).path):
                queue.append((link, 0, text))  # language home page: a start page of its own
            elif (depth < 2 and in_scope(link, scope) and link not in seen_pages and not FILE.search(link)
                  and (depth == 0 or PAGE_KW.search(urlsplit(link).path) or PAGE_KW.search(text))):
                queue.append((link, depth + 1, text))
        pages_with_files += n > 0
        if n:
            log.info(f"{f['id']} d{depth} {n:>3} files  {url}")
    full = [l for l, n in per_lang.items() if n >= (MAX_PAGES_SLOW if slow else MAX_PAGES if l == default_lang else MAX_PAGES_OTHER)]
    langs = {l: sum(r["lang"] == l for r in rows) for l in ("de", "fr", "it") if any(r["lang"] == l for r in rows)}
    log.info(f"{f['id']}: discovery scanned {len(seen_pages)} pages {per_lang} ({pages_with_files} with files), "
             f"{len(rows)} files planned {langs}" + (f", page limit reached for {full}" if full else ""))
    return rows


def valid_from(title: str) -> str | None:
    if m := DATE.search(title):
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    if m := YEAR.search(title):
        return f"{m.group(1)}-01-01"
    return None


def cmd_plan(ids: list[str]):
    old = [json.loads(l) for l in PLAN.read_text().splitlines()] if PLAN.exists() else []
    funds = load_funds(ids)
    keep = [r for r in old if r["fund"] not in {f["id"] for f in funds}]
    rows = []

    def write(done_ids: set):  # after each fund: replanned funds so far + old rows of funds not yet replanned
        pending = [r for r in old if r["fund"] in {f["id"] for f in funds} - done_ids]
        with open(PLAN, "w") as fh:
            for r in keep + pending + rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    for i, f in enumerate(funds):
        if i:
            write({x["id"] for x in funds[:i]})
        if not f.get("pages"):
            try:
                rows += discover(f)
            except Exception as e:
                log.error(f"{f['id']}: discovery failed: {type(e).__name__}: {e}")
            continue
        for lang, pages in f["pages"].items():
            seen = set()
            for page in pages:
                r = http.get(page)
                if r.status_code != 200:
                    log.error(f"{f['id']} {lang} {page}: HTTP {r.status_code}")
                    continue
                n = 0
                for m in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', r.text, re.S):
                    url = urljoin(page, html.unescape(m.group(1)))
                    title = html.unescape(re.sub(r"<[^>]+>|\s+", " ", m.group(2))).strip()
                    if (not re.search(f["link"], url) or url in seen or (f.get("skip") and re.search(f["skip"], title))
                            or (f.get("include") and not re.search(f["include"], title))):
                        continue
                    seen.add(url)
                    n += 1
                    key = re.sub(r"[^\w.\-]+", "_", unquote(url.split("?")[0].rstrip("/").split("/download_file/")[-1]))[-120:]
                    if f.get("key"):  # regex whose group 1 is a stable file id in the URL
                        key = re.search(f["key"], url).group(1)
                    rows.append({"id": f"{SOURCE}:{f['id']}/{lang}/{key}", "fund": f["id"], "fund_name": f["name"],
                                 "lang": lang, "title": title or unquote(url.rsplit("/", 1)[-1]), "page": page, "url": url,
                                 "valid_from": valid_from(title),
                                 "doc_type": "fund_report" if REPORT.search(title) else "fund_regulation"})
                log.info(f"{f['id']} {lang} {n:>3} files  {page}")
        log.info(f"{f['id']}: {sum(r['fund'] == f['id'] for r in rows)} files planned")
    write({f["id"] for f in funds})
    log.info(f"plan written: {len(keep) + len(rows)} files ({len(rows)} replanned) -> {PLAN.relative_to(ROOT)}")


def ext_of(content: bytes, ctype: str) -> str:
    if content[:4] == b"%PDF":
        return ".pdf"
    if content[:2] == b"PK":
        return ".docx" if "word" in ctype else ".xlsx" if "sheet" in ctype else ".zip"
    return ".html" if "html" in ctype else ".bin"


def cmd_fetch(ids: list[str]):
    manifest = Manifest()
    funds = {f["id"]: f for f in load_funds([])}
    rows = [json.loads(l) for l in PLAN.read_text().splitlines()]
    rows = [r for r in rows if not ids or r["fund"] in ids]
    done = skipped = failed = 0
    total = 0
    for i, r in enumerate(rows, 1):
        if manifest.have(r["id"]):
            skipped += 1
            continue
        if total > MAX_FETCH_BYTES:
            log.error(f"size guard: {total / 1e9:.2f} GB downloaded in this run, stopping before {r['id']} (CLAUDE.md 5 GB rule)")
            break
        try:
            resp = http.get(r["url"])
            resp.raise_for_status()
        except Exception as e:
            failed += 1
            log.error(f"[{i}/{len(rows)}] FAIL {r['id']} {r['url']}: {e}")
            continue
        ext = ext_of(resp.content, resp.headers.get("Content-Type", ""))
        if ext == ".html":
            failed += 1
            log.error(f"[{i}/{len(rows)}] FAIL {r['id']}: got HTML, not a file ({r['url']})")
            continue
        # unique per URL (an earlier version took 12 chars of the id, which collided for discovered funds: MPK 2026-10-16)
        name = re.sub(r"[^\w.\-]+", "_", r["title"])[:90] + "_" + sha256_bytes(r["url"].encode())[:8] + ext
        path = RAW / SOURCE / r["fund"] / r["lang"] / name
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(resp.content)
        except OSError as e:
            failed += 1
            log.error(f"[{i}/{len(rows)}] FAIL write {r['id']} {path}: {e}")
            continue
        total += len(resp.content)
        manifest.add({
            "id": r["id"], "source": SOURCE, "doc_type": r.get("doc_type", "fund_regulation"), "title": f"{r['fund_name']} | {r['title']}",
            "lang": r["lang"], "url": r["url"], "retrieved_at": now_iso(), "sha256": sha256_bytes(resp.content),
            "path_raw": str(path.relative_to(ROOT)), "path_text": None, "sr_number": None,
            "valid_from": None if r.get("doc_type") == "fund_report" else r["valid_from"], "valid_to": None,
            "date_published": None,
            "licence_note": funds[r["fund"]].get("licence", DEFAULT_LICENCE), "parent_id": f"{SOURCE}:{r['fund']}",
        })
        done += 1
        log.info(f"[{i}/{len(rows)}] {r['fund']} {r['lang']} {len(resp.content) / 1e3:.0f} kB {r['title'][:80]}")
    log.info(f"fetch finished: downloaded={done} ({total / 1e6:.0f} MB) skipped={skipped} failed={failed}")


if __name__ == "__main__":
    {"plan": cmd_plan, "fetch": cmd_fetch}[sys.argv[1]](sys.argv[2:])
