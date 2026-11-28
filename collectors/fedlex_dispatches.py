"""Federal Council dispatches (Botschaften, BBl) behind the acts in fedlex_acts.yaml.

Chain in JOLux: cc <- impactToLegalResource <- impact <- amending act (oc) <- legislative project (proj)
-> draftHasLegislativeTask -> event -> legislativeTaskHasResultingLegalResource -> fga with
typeDocument resource-type/23 ("Botschaft des Bundesrates"). This only covers projects from ~1999 on;
older dispatches only exist as Federal Archives scans (robots.txt-blocked, see STATUS.md).
Newer impacts point to article-level resources (cc/.../art_N), so both forms are matched.

Each dispatch is tagged `core` (amends one of our acts other than BV and the `partial: true` acts, or the title
concerns pensions) or `incidental` (e.g. popular initiatives that only touch BV, or company-law changes to the OR).
Acts with `dispatch_rule: title` in fedlex_acts.yaml are treated like partial acts (e.g. army reforms that touch MVG).

Usage:
    uv run collectors/fedlex_dispatches.py plan    # -> meta/fedlex_dispatches_plan.jsonl
    uv run collectors/fedlex_dispatches.py relabel # recompute relevance in the plan after a rule change
    uv run collectors/fedlex_dispatches.py fetch [--all]   # core only unless --all
"""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
from common import META, RAW, ROOT, Manifest, get_logger, now_iso, sha256_bytes
from fedlex import ELI, LANG_FILTER, LANGS, http, lang_of, public_url, sparql

SOURCE = "fedlex"
PLAN = META / "fedlex_dispatches_plan.jsonl"
BOTSCHAFT = "<https://fedlex.data.admin.ch/vocabulary/resource-type/23>"
FORMAT_PREFERENCE = ["xml", "html", "pdf-a", "pdf", "docx", "doc"]
CORE = re.compile(
    r"Vorsorge|AHV|Alters|Hinterlassen|Invalid|Ergänzungsleistung|Sozialversicherung|Freizügigkeit|"
    r"Unfallversicherung|Säule|Rentenalter|Pensionskass|BVG|IV-Revision|soziale Sicherheit|Militärversicherung|"
    r"Überbrückungsleistung|Hilfsmittel", re.I)
# Dispatches approved as core by hand although the rule says incidental.
CORE_OVERRIDE = {
    "https://fedlex.data.admin.ch/eli/fga/2002/316": "NFA 2001: reorganises EL financing (approved 2026-10-15)",
}
LICENCE = "Fedlex BBl; official texts not protected by copyright (Art. 5 URG)"
log = get_logger(SOURCE + "_dispatches")


OC_RE = re.compile(r"^(https://fedlex\.data\.admin\.ch/eli/oc/[^/]+/[^/]+)")


def amending_acts(cc: str) -> set[str]:
    """Amending acts (eli/oc/...) recorded as impacting the act or any of its subdivisions."""
    rows = sparql(f"""SELECT DISTINCT ?src WHERE {{
      {{ ?imp jolux:impactToLegalResource <{cc}/text> }}
      UNION {{ ?sub jolux:legalResourceSubdivisionIsPartOf <{cc}> . ?imp jolux:impactToLegalResource ?sub }}
      ?imp jolux:impactFromLegalResource ?src . }}""")
    return {m.group(1) for r in rows if (m := OC_RE.match(r["src"]))}


def dispatches_for(cc: str) -> list[dict]:
    # Two simple queries joined in Python: the endpoint mishandles a join on a computed IRI.
    ocs = sorted(amending_acts(cc))
    out = []
    for i in range(0, len(ocs), 40):
        values = " ".join(f"<{o}>" for o in ocs[i:i + 40])
        out += sparql(f"""SELECT DISTINCT ?fga ?date ?hid WHERE {{
          VALUES ?oc {{ {values} }}
          ?proj jolux:hasResultingLegalResource ?oc ; jolux:draftHasLegislativeTask ?ev .
          ?ev jolux:legislativeTaskHasResultingLegalResource ?fga .
          ?fga jolux:typeDocument {BOTSCHAFT} ; jolux:dateDocument ?date .
          OPTIONAL {{ ?fga jolux:historicalId ?hid }} }}""")
    return list({r["fga"]: r for r in out}.values())


def files_for(fga: str) -> dict:
    """{lang: {"title": ..., "formats": {fmt: url}}}"""
    out = defaultdict(lambda: {"title": None, "formats": {}})
    for r in sparql(f"""SELECT ?l ?t ?f ?file WHERE {{
          <{fga}> jolux:isRealizedBy ?e . ?e jolux:language ?l . {LANG_FILTER}
          OPTIONAL {{ ?e jolux:title ?t }}
          OPTIONAL {{ ?e jolux:isEmbodiedBy ?m . ?m jolux:userFormat ?f ; jolux:isExemplifiedBy ?file }} }}"""):
        d = out[lang_of(r["l"])]
        d["title"] = d["title"] or r.get("t")
        if r.get("f"):
            d["formats"][r["f"].rsplit("/", 1)[-1]] = r["file"]
    return out


def title_only_acts(acts: list[dict]) -> set[str]:
    """Acts whose dispatches only count as core via the title (BV, partial acts, dispatch_rule: title)."""
    return {a["short"] for a in acts if a.get("partial") or a.get("dispatch_rule") == "title"} | {"BV"}


def relevance_of(fga: str, acts: list[str], title_de: str, title_only: set[str]) -> str:
    if fga in CORE_OVERRIDE:
        return "core"
    return "core" if (set(acts) - title_only or CORE.search(title_de)) else "incidental"


def cmd_plan():
    acts = yaml.safe_load((ROOT / "meta/fedlex_acts.yaml").read_text())["acts"]
    found: dict[str, dict] = {}
    partial = title_only_acts(acts)
    for act in acts:
        if act["doc_type"] == "ordinance":  # Federal Council ordinances have no dispatch
            continue
        rows = dispatches_for(ELI + act["cc"])
        for r in rows:
            d = found.setdefault(r["fga"], {"fga": r["fga"], "date": r["date"], "hid": r.get("hid"), "acts": []})
            d["acts"].append(act["short"])
        log.info(f"{act['short']:<11} dispatches={len(rows)}")
    log.info(f"distinct dispatches: {len(found)}; resolving titles and files")

    out = []
    for i, d in enumerate(sorted(found.values(), key=lambda x: x["date"]), 1):
        files = files_for(d["fga"])
        title_de = files.get("de", {}).get("title") or ""
        relevance = relevance_of(d["fga"], d["acts"], title_de, partial)
        for lang in LANGS.values():
            f = files.get(lang)
            fmts = f["formats"] if f else {}
            fmt = next((x for x in FORMAT_PREFERENCE if x in fmts), None)
            out.append({
                "id": f"fedlex:{d['fga'].removeprefix('https://fedlex.data.admin.ch/eli/')}/{lang}",
                "fga": d["fga"], "date": d["date"], "historical_id": d["hid"], "acts": sorted(set(d["acts"])),
                "relevance": relevance, "lang": lang, "title": f["title"] if f else None,
                "formats": sorted(fmts), "chosen_format": fmt, "url": public_url(fmts[fmt]) if fmt else None,
            })
        log.info(f"[{i}/{len(found)}] {d['date']} {relevance:<10} {','.join(sorted(set(d['acts'])))[:30]:<30} {title_de[:80]}")
    with open(PLAN, "w") as fh:
        for r in out:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    n_core = len({r["fga"] for r in out if r["relevance"] == "core"})
    log.info(f"plan written: {len(found)} dispatches ({n_core} core, {len(found) - n_core} incidental), "
             f"{sum(1 for r in out if r['url'])} files -> {PLAN.relative_to(ROOT)}")


def cmd_relabel():
    """Recompute `relevance` in the existing plan after changing the rule (no SPARQL)."""
    acts = yaml.safe_load((ROOT / "meta/fedlex_acts.yaml").read_text())["acts"]
    title_only = title_only_acts(acts)
    rows = [json.loads(l) for l in PLAN.read_text().splitlines()]
    title_de = {r["fga"]: r["title"] or "" for r in rows if r["lang"] == "de"}
    changed = set()
    for r in rows:
        new = relevance_of(r["fga"], r["acts"], title_de.get(r["fga"], ""), title_only)
        if new != r["relevance"]:
            changed.add((r["fga"], r["relevance"], new, title_de.get(r["fga"], "")))
            r["relevance"] = new
    for fga, old, new, t in sorted(changed):
        log.info(f"relabel {old} -> {new}: {t[:100]}")
    with open(PLAN, "w") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    n_core = len({r["fga"] for r in rows if r["relevance"] == "core"})
    log.info(f"relabel done: {len(changed)} changed; {n_core} core, {len(title_de) - n_core} incidental")


def cmd_fetch(include_all: bool):
    manifest = Manifest()
    rows = [json.loads(l) for l in PLAN.read_text().splitlines()]
    todo = [r for r in rows if r["url"] and (include_all or r["relevance"] == "core")]
    log.info(f"fetch: {len(todo)} files ({'all' if include_all else 'core only'})")
    done = skipped = failed = 0
    for i, r in enumerate(todo, 1):
        if manifest.have(r["id"]):
            skipped += 1
            continue
        try:
            resp = http.get(r["url"])
            resp.raise_for_status()
        except Exception as e:
            failed += 1
            log.error(f"[{i}/{len(todo)}] FAIL {r['id']} {r['url']}: {e}")
            continue
        name = r["url"].rsplit("/", 1)[-1].split("?")[0]
        if not re.search(r"\.\w{2,5}$", name):
            name = f"{r['fga'].rsplit('/', 2)[-2]}-{r['fga'].rsplit('/', 1)[-1]}-{r['lang']}.pdf"
        path = RAW / SOURCE / "fga" / r["fga"].split("/eli/fga/")[1] / r["lang"] / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(resp.content)
        manifest.add({
            "id": r["id"], "source": SOURCE, "doc_type": "dispatch", "title": r["title"], "lang": r["lang"],
            "url": r["url"], "retrieved_at": now_iso(), "sha256": sha256_bytes(resp.content),
            "path_raw": str(path.relative_to(ROOT)), "path_text": None, "sr_number": None,
            "valid_from": None, "valid_to": None, "date_published": r["date"], "licence_note": LICENCE,
            "parent_id": None,
        })
        done += 1
        log.info(f"[{i}/{len(todo)}] {r['date']} {r['lang']} {r['chosen_format']} {len(resp.content) / 1e6:.1f} MB {(r['title'] or '')[:70]}")
    log.info(f"fetch finished: downloaded={done} skipped={skipped} failed={failed}")


if __name__ == "__main__":
    if sys.argv[1] == "plan":
        cmd_plan()
    elif sys.argv[1] == "relabel":
        cmd_relabel()
    else:
        cmd_fetch("--all" in sys.argv)
