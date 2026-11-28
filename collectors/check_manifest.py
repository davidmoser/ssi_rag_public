"""Check meta/manifest.jsonl against the files on disk and print counts for STATUS.md.

Usage: uv run collectors/check_manifest.py
"""
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import ROOT, Manifest, sha256_file


def main():
    m = Manifest()
    recs = list(m.by_id.values())
    missing_raw, bad_sha, missing_text = [], [], []
    size = 0
    for r in recs:
        p = ROOT / r["path_raw"]
        if not p.exists():
            missing_raw.append(r["id"])
            continue
        size += p.stat().st_size
        if sha256_file(p) != r["sha256"]:
            bad_sha.append(r["id"])
        if not r.get("path_text") or not (ROOT / r["path_text"]).exists():
            missing_text.append(r["id"])
    by = Counter((r["source"], r["doc_type"], r["lang"]) for r in recs)
    print(f"records: {len(recs)}  raw size: {size / 1e6:.0f} MB")
    for (src, dt, lang), n in sorted(by.items()):
        print(f"  {src:<10} {dt:<10} {lang}: {n}")
    print(f"missing raw: {len(missing_raw)}  sha256 mismatch: {len(bad_sha)}  without text: {len(missing_text)}")
    for label, ids in (("missing raw", missing_raw), ("sha mismatch", bad_sha), ("without text", missing_text)):
        for i in ids[:5]:
            print(f"  {label}: {i}")


if __name__ == "__main__":
    main()
