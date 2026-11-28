"""Fedlex collector: all historical consolidations of the acts in fedlex_acts.yaml, in de/fr/it.

Metadata comes from the SPARQL endpoint (JOLux). Files are listed under
https://fedlex.data.admin.ch/filestore/..., which that host's robots.txt disallows, so they are
fetched from the identical path on https://www.fedlex.admin.ch/filestore/... (robots.txt allows it).

Per consolidation and language one file is taken, by preference xml > html > pdf-a > docx > doc
(XML/HTML only exist for consolidations from about 2021 on).

Usage:
    uv run collectors/fedlex.py plan    # list everything into meta/fedlex_plan.jsonl, estimate volume
    uv run collectors/fedlex.py fetch   # download into raw/fedlex/, append to meta/manifest.jsonl
"""
import json
import random
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
from common import META, RAW, ROOT, Manifest, PoliteSession, get_logger, now_iso, sha256_bytes

SOURCE = "fedlex"
SPARQL = "https://fedlex.data.admin.ch/sparqlendpoint"
ELI = "https://fedlex.data.admin.ch/eli/cc/"
LANGS = {"DEU": "de", "FRA": "fr", "ITA": "it"}
FORMAT_PREFERENCE = ["xml", "html", "pdf-a", "docx", "doc"]
PLAN = META / "fedlex_plan.jsonl"
LICENCE = "Fedlex; official texts not protected by copyright (Art. 5 URG); SR is not the legally binding version (AS is)"

PREFIX = """PREFIX jolux: <http://data.legilux.public.lu/resource/ontology/jolux#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
"""
LANG_FILTER = "FILTER(?l IN (" + ",".join(
    f"<http://publications.europa.eu/resource/authority/language/{l}>" for l in LANGS) + "))"

log = get_logger(SOURCE)
http = PoliteSession()


def sparql(query: str) -> list[dict]:
    r = http.post(SPARQL, data={"query": PREFIX + query},
                  headers={"Accept": "application/sparql-results+json"}, timeout=300)
    r.raise_for_status()
    return [{k: v["value"] for k, v in b.items()} for b in r.json()["results"]["bindings"]]


def lang_of(uri: str) -> str:
    return LANGS[uri.rsplit("/", 1)[-1]]


def public_url(file_uri: str) -> str:
    return file_uri.replace("https://fedlex.data.admin.ch/filestore/", "https://www.fedlex.admin.ch/filestore/", 1)


def plan_act(act: dict) -> list[dict]:
    cc = ELI + act["cc"]
    titles = {lang_of(r["l"]): r["title"] for r in sparql(f"""
        SELECT ?l ?title WHERE {{ <{cc}> jolux:isRealizedBy ?e . ?e jolux:language ?l ; jolux:title ?title . {LANG_FILTER} }}""")}
    consolidations = sparql(f"""
        SELECT ?c ?d ?dend WHERE {{
          ?c jolux:isMemberOf <{cc}> ; jolux:dateApplicability ?d .
          OPTIONAL {{ ?c jolux:dateEndApplicability ?dend }} }} ORDER BY ?d""")
    files = sparql(f"""
        SELECT ?c ?l ?f ?file WHERE {{
          ?c jolux:isMemberOf <{cc}> ; jolux:isRealizedBy ?e .
          ?e jolux:language ?l ; jolux:isEmbodiedBy ?m . {LANG_FILTER}
          ?m jolux:userFormat ?f ; jolux:isExemplifiedBy ?file . }}""")

    by_cons: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    for r in files:
        by_cons[(r["c"], lang_of(r["l"]))][r["f"].rsplit("/", 1)[-1]] = r["file"]

    rows = []
    dates = sorted({r["d"] for r in consolidations})
    for r in consolidations:
        d = r["d"]
        nxt = next((x for x in dates if x > d), None)
        valid_to = r.get("dend") or (str(date.fromisoformat(nxt) - timedelta(days=1)) if nxt else None)
        for lang in LANGS.values():
            formats = by_cons.get((r["c"], lang), {})
            fmt = next((f for f in FORMAT_PREFERENCE if f in formats), None)
            rows.append({
                "id": f"fedlex:{r['c'].removeprefix('https://fedlex.data.admin.ch/eli/')}/{lang}",
                "sr_number": act["sr"], "short": act["short"], "doc_type": act["doc_type"],
                "cc": act["cc"], "consolidation": r["c"], "lang": lang,
                "title": titles.get(lang), "valid_from": d, "valid_to": valid_to,
                "formats": sorted(formats), "chosen_format": fmt,
                "url": public_url(formats[fmt]) if fmt else None,
            })
    return rows


def cmd_plan(only: str | None = None):
    """only: comma-separated short names; plans just those acts and keeps the other acts' rows in the plan."""
    acts = yaml.safe_load((ROOT / "meta/fedlex_acts.yaml").read_text())["acts"]
    rows = []
    if only:
        names = set(only.split(","))
        acts = [a for a in acts if a["short"] in names]
        assert len(acts) == len(names), f"unknown acts: {names - {a['short'] for a in acts}}"
        ccs = {a["cc"] for a in acts}
        rows = [r for r in map(json.loads, PLAN.read_text().splitlines()) if r["cc"] not in ccs]
    for act in acts:
        act_rows = plan_act(act)
        n_cons = len({r["consolidation"] for r in act_rows})
        n_files = sum(1 for r in act_rows if r["url"])
        fmts = defaultdict(int)
        for r in act_rows:
            fmts[r["chosen_format"] or "MISSING"] += 1
        log.info(f"{act['sr']:<17} {act['short']:<11} consolidations={n_cons:<4} files={n_files:<4} {dict(fmts)}")
        rows += act_rows
    with open(PLAN, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    with_url = [r for r in rows if r["url"]]
    log.info(f"TOTAL rows={len(rows)} downloadable={len(with_url)} missing={len(rows) - len(with_url)} -> {PLAN.relative_to(ROOT)}")

    # Volume estimate: HEAD a random sample per format.
    random.seed(0)
    by_fmt = defaultdict(list)
    for r in with_url:
        by_fmt[r["chosen_format"]].append(r)
    total = 0.0
    for fmt, rs in by_fmt.items():
        sample = random.sample(rs, min(6, len(rs)))
        sizes = [int(http.request("HEAD", r["url"]).headers.get("Content-Length", 0)) for r in sample]
        avg = sum(sizes) / len(sizes)
        total += avg * len(rs)
        log.info(f"size estimate {fmt:<6} n={len(rs):<5} avg={avg / 1e6:.2f} MB -> {avg * len(rs) / 1e9:.2f} GB")
    log.info(f"ESTIMATED TOTAL {total / 1e9:.2f} GB")


def cmd_fetch():
    manifest = Manifest()
    rows = [json.loads(l) for l in PLAN.read_text().splitlines()]
    todo = [r for r in rows if r["url"]]
    log.info(f"fetch: {len(todo)} files planned")
    done = skipped = failed = 0
    for i, r in enumerate(todo, 1):
        if manifest.have(r["id"]):
            skipped += 1
            continue
        rel = r["consolidation"].removeprefix(ELI)  # e.g. 1983/797_797_797/20250101
        path = RAW / SOURCE / "cc" / rel / r["lang"] / r["url"].rsplit("/", 1)[-1]
        try:
            resp = http.get(r["url"])
            resp.raise_for_status()
        except Exception as e:
            failed += 1
            log.error(f"[{i}/{len(todo)}] FAIL {r['id']} {r['url']}: {e}")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(resp.content)
        manifest.add({
            "id": r["id"], "source": SOURCE, "doc_type": r["doc_type"], "title": r["title"],
            "lang": r["lang"], "url": r["url"], "retrieved_at": now_iso(),
            "sha256": sha256_bytes(resp.content), "path_raw": str(path.relative_to(ROOT)),
            "path_text": None, "sr_number": r["sr_number"], "valid_from": r["valid_from"],
            "valid_to": r["valid_to"], "date_published": None, "licence_note": LICENCE,
            "parent_id": f"fedlex:cc/{r['cc']}",
        })
        done += 1
        log.info(f"[{i}/{len(todo)}] {r['short']} {r['valid_from']} {r['lang']} {r['chosen_format']} {len(resp.content) / 1e3:.0f} kB")
    log.info(f"fetch finished: downloaded={done} skipped={skipped} failed={failed}")


if __name__ == "__main__":
    {"plan": cmd_plan, "fetch": cmd_fetch}[sys.argv[1]](*sys.argv[2:])
