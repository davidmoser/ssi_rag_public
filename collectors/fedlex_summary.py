"""Per-collection counts for the Fedlex entry in meta/legal_sources.yaml and STATUS.md.

Groups acts from fedlex_acts.yaml into collections and reports, from the plans and the manifest:
consolidations, language slots, files collected, slots without any file (past / future), and acts with no file at all.

Usage: uv run collectors/fedlex_summary.py
"""
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
from common import META, ROOT, Manifest

SEED = {"BV", "ATSG", "ATSV", "AHVG", "AHVV", "IVG", "IVV", "ELG", "ELG-1965", "ELV", "BVG", "BVV1", "BVV1-1983",
        "BVV2", "BVV3", "WEFV", "FZG", "FZV", "UVG"}
COORDINATION = {"FZA", "VO883/2004", "VO987/2009", "VO1408/71", "VO574/72", "EFTA"}


def collection_of(act: dict) -> str:
    s = act["short"]
    if s in SEED:
        return "seed_acts"
    if s in COORDINATION:
        return "eu_efta_coordination"
    if s.startswith(("SSA-", "VV-")):
        return "bilateral_agreements"
    if act.get("partial"):
        return "partial_acts"
    return "added_acts"


def main():
    today = date.today().isoformat()
    acts = yaml.safe_load((ROOT / "meta/fedlex_acts.yaml").read_text())["acts"]
    coll = {a["short"]: collection_of(a) for a in acts}
    manifest = Manifest()
    plan = [json.loads(l) for l in (META / "fedlex_plan.jsonl").read_text().splitlines()]

    stats = defaultdict(Counter)
    files_per_act = Counter()
    size = Counter()
    for r in plan:
        c = coll[r["short"]]
        st = stats[c]
        st["slots"] += 1
        rec = manifest.by_id.get(r["id"])
        if r["url"]:
            files_per_act[r["short"]] += 1
        if r["url"] and rec:
            st["files"] += 1
            st[f"fmt_{r['chosen_format']}"] += 1
            p = ROOT / rec["path_raw"]
            size[c] += p.stat().st_size if p.exists() else 0
        elif r["url"]:
            st["planned_not_fetched"] += 1
        elif r["valid_from"] > today:
            st["missing_future"] += 1
        else:
            st["missing_past"] += 1
            st["missing_past_pre2000" if r["valid_from"] < "2000" else "missing_past_2000plus"] += 1
    for a in acts:
        stats[coll[a["short"]]]["acts"] += 1
    no_file = defaultdict(list)
    for a in acts:
        if not files_per_act[a["short"]]:
            no_file[coll[a["short"]]].append(a["short"])

    for c, st in stats.items():
        print(f"{c}: acts={st['acts']} slots={st['slots']} files={st['files']} "
              f"(xml={st['fmt_xml']} pdf-a={st['fmt_pdf-a']} other={st['files'] - st['fmt_xml'] - st['fmt_pdf-a']}) "
              f"size={size[c] / 1e6:.0f} MB missing_past={st['missing_past']} "
              f"(pre2000={st['missing_past_pre2000']}, 2000+={st['missing_past_2000plus']}) "
              f"missing_future={st['missing_future']} not_fetched={st['planned_not_fetched']}")
        if no_file[c]:
            print(f"  acts with no file on Fedlex: {', '.join(no_file[c])}")

    dplan = META / "fedlex_dispatches_plan.jsonl"
    if dplan.exists():
        d = [json.loads(l) for l in dplan.read_text().splitlines()]
        by_rel = Counter(r["relevance"] for r in d if r["lang"] == "de")
        got = sum(1 for r in d if manifest.have(r["id"]))
        print(f"dispatches: {dict(by_rel)} files_collected={got}")


if __name__ == "__main__":
    main()
