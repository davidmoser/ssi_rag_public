"""Random samples of social-insurance court decisions from Hugging Face datasets (Phase 4, benchmark seed material).

Per dataset: N social-insurance rows, sampled from blocks of 100 consecutive rows at random offsets of the whole split
(HF datasets-server /rows; seed SEED): per block one social-insurance row is picked at random, until N distinct rows.
Near-random (at most one row per block); the full datasets (up to 8 GB) are not downloaded. Each row is stored as served
(JSON) in raw/<source>/<decision_id>.json. The dataset commit sha at sampling time is recorded in the manifest title.
(A first attempt on 2026-10-16 used /filter, one row per request; the server's filter index was too slow — 5 rows
of swiss_leading_decisions from it remain, parent_id <source>:sample-20261016.)

Subsets (user decision 2026-10-16):
- rcds/swiss_leading_decisions: chamber CH_BGE_007 (BGE V, social insurance law)
- rcds/swiss_rulings: law_area = Social
- voilaj/swiss-caselaw: legal_area in VOILAJ_AREAS (social insurance, de/fr/it; liability insurance and the broad
  "health care & social security" areas excluded)

Usage: uv run collectors/hf_caselaw_sample.py      # idempotent: the same seed gives the same rows; skips rows on disk
"""
import json
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import RAW, ROOT, Manifest, PoliteSession, get_logger, now_iso, sha256_bytes

N, SEED = 100, 20261016
API = "https://datasets-server.huggingface.co"
VOILAJ_AREAS = [
    "Invalidenversicherung", "Unfallversicherung", "Assurance-invalidité", "Arbeitslosenversicherung",
    "Alters- und Hinterlassenenversicherung", "Assurance-accidents", "Krankenversicherung", "Berufliche Vorsorge",
    "Assurance-chômage", "Ergänzungsleistung", "Assurance-vieillesse et survivants", "Assurance-maladie",
    "Assicurazione per l'invalidità", "Prévoyance professionnelle", "Assicurazione contro gli infortuni",
    "Prestations complémentaires à l'AVS/AI", "Assicurazione per la vecchiaia e per i superstiti",
    "Assicurazione contro la disoccupazione", "Assicurazione contro le malattie", "Previdenza professionnale",
    "Militärversicherung", "Familienzulagen in der Landwirtschaft", "Familienzulagen und kantonale Sozialversicherung",
    "Assurance militaire", "Allocation familiale et assurance sociale cantonale", "Assegni familiari nell'agricoltura",
    "Régime allocations et pertes de gain", "Assegni familiari e assicurazione sociale cantonale", "Assicurazione militare",
]
IS_SOCIAL = {
    "rcds/swiss_leading_decisions": lambda r: r.get("chamber") == "CH_BGE_007",
    "rcds/swiss_rulings": lambda r: r.get("law_area") == "Social",
    "voilaj/swiss-caselaw": lambda r: r.get("legal_area") in VOILAJ_AREAS,
}
MAX_BLOCKS = 1500
SAMPLES = [
    {"source": "hf_rcds_swiss_leading_decisions", "repo": "rcds/swiss_leading_decisions",
     "where": "\"chamber\"='CH_BGE_007'", "licence": "CC-BY-SA-4.0 (dataset card); share-alike applies to derived items"},
    {"source": "hf_rcds_swiss_misc", "repo": "rcds/swiss_rulings",
     "where": "\"law_area\"='Social'", "licence": "CC-BY-SA-4.0 (dataset card); share-alike applies to derived items"},
    {"source": "hf_voilaj_swiss_caselaw", "repo": "voilaj/swiss-caselaw",
     "where": "\"legal_area\" IN (" + ", ".join("'" + a.replace("'", "''") + "'" for a in VOILAJ_AREAS) + ")",
     "licence": "CC0-1.0 as declared by the uploader (validity over upstream sources unconfirmed)"},
]
log = get_logger("hf_caselaw_sample")
http = PoliteSession()


def filter_rows(repo: str, where: str, offset: int) -> dict:
    """One filtered row. The server answers 500 "index is loading" while it builds a dataset's index: wait up to 10 min."""
    for attempt in range(20):
        r = http.get(f"{API}/filter", params={"dataset": repo, "config": "default", "split": "train", "where": where,
                                              "offset": offset, "length": 1}, timeout=180)
        if r.status_code == 500 and "loading" in r.text:
            log.info(f"{repo}: server index loading, retry in 30 s ({attempt + 1}/20)")
            time.sleep(30)
            continue
        r.raise_for_status()
        return r.json()
    r.raise_for_status()
    return r.json()


def rows_block(repo: str, offset: int) -> dict:
    r = http.get(f"{API}/rows", params={"dataset": repo, "config": "default", "split": "train", "offset": offset,
                                        "length": 100}, timeout=180)
    r.raise_for_status()
    return r.json()


def main():
    manifest = Manifest()
    for s in SAMPLES:
        repo, parent = s["repo"], f"{s['source']}:sample-blocks-{SEED}"
        sha = http.get(f"https://huggingface.co/api/datasets/{repo}", timeout=60).json().get("sha", "?")
        total = rows_block(repo, 0)["num_rows_total"]
        have = {r["id"].rsplit("/", 1)[-1] for r in manifest.by_id.values() if r.get("parent_id") == parent}
        rng = random.Random(f"{SEED}:{repo}")
        log.info(f"{repo} @ {sha[:8]}: {total} rows; {len(have)} already sampled; target {N}")
        blocks = 0
        while len(have) < N and blocks < MAX_BLOCKS:
            off = rng.randrange(0, max(1, total - 100))
            blocks += 1
            try:
                rows = rows_block(repo, off)["rows"]
            except Exception as e:
                log.error(f"{repo} block {off}: {e}")
                continue
            social = [x for x in rows if IS_SOCIAL[repo](x["row"])]
            if not social:
                continue
            x = rng.choice(social)
            row, k = x["row"], off + rows.index(x)
            did = str(row.get("decision_id") or k)
            if did in have:
                continue
            content = json.dumps({"dataset": repo, "dataset_sha": sha, "subset": s["where"], "row_index": k,
                                  "method": f"blocks of 100 at random offsets, 1 social row per block, seed {SEED}",
                                  "row": row, "truncated_cells": x.get("truncated_cells", [])},
                                 ensure_ascii=False, indent=1).encode()
            path = RAW / s["source"] / "blocks" / f"{re.sub(r'[^\w.-]+', '_', did)[:100]}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            lang = row.get("language") if row.get("language") in ("de", "fr", "it") else None
            d = row.get("decision_date") or row.get("date")
            # rcds datasets store dates as epoch milliseconds
            date = (datetime.fromtimestamp(d / 1000, tz=timezone.utc).date().isoformat() if isinstance(d, (int, float))
                    else (str(d)[:10] if d else None))
            manifest.add({
                "id": f"{s['source']}:blocks/{did}", "source": s["source"], "doc_type": "decision",
                "title": f"{repo}@{sha[:8]} sample | {row.get('file_number') or row.get('docket_number') or did}",
                "lang": lang, "url": f"{API}/rows?dataset={repo}&offset={k}&length=1", "retrieved_at": now_iso(),
                "sha256": sha256_bytes(content), "path_raw": str(path.relative_to(ROOT)), "path_text": None,
                "sr_number": None, "valid_from": None, "valid_to": None, "date_published": date,
                "licence_note": s["licence"], "parent_id": parent,
            })
            have.add(did)
            log.info(f"[{len(have)}/{N}] {s['source']} row {k} {did} {lang} {date} "
                     f"{row.get('legal_area') or row.get('law_area') or row.get('chamber')} ({blocks} blocks)")
        log.info(f"{repo}: {len(have)} sampled from {blocks} blocks")
    log.info("hf_caselaw_sample finished")


if __name__ == "__main__":
    main()
