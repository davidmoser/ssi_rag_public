"""Hugging Face datasets downloaded in full at a pinned commit (Phase 4, benchmark seed material): LEXam, LEXam-hard.

Files come from https://huggingface.co/datasets/<repo>/resolve/<sha>/<file> into raw/<source>/<sha[:8]>/<file>.
The commit sha is pinned in DATASETS (re-pin deliberately to update). Licence from the dataset card.

Usage: uv run collectors/hf_datasets.py      # idempotent
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import RAW, ROOT, Manifest, PoliteSession, get_logger, now_iso, sha256_bytes

DATASETS = {
    "lexam": {"repo": "LEXam-Benchmark/LEXam", "sha": "31e57ae395f92ed7284a4c28d278c55da892b898",
              "licence": "CC-BY-4.0 (dataset card); attribution: LEXam, arXiv:2505.12864",
              "files": ["README.md", "eval.yaml", "open_question/test-00000-of-00001.parquet",
                        "open_question/dev-00000-of-00001.parquet", "mcq_4_choices/test-00000-of-00001.parquet",
                        "mcq_8_choices/test-00000-of-00001.parquet", "mcq_16_choices/test-00000-of-00001.parquet",
                        "mcq_32_choices/test-00000-of-00001.parquet"]},
    "lexam_hard": {"repo": "joelniklaus/LEXam-hard", "sha": "003e08062e24319b6d8835712b15278d6ebccbd7",
                   "licence": "CC-BY-4.0 (dataset card); subset of LEXam",
                   "files": ["README.md", "eval.yaml", "data/test-00000-of-00001.parquet",
                             "reproduction/review.md", "reproduction/manifest.json"]},
}
log = get_logger("hf_datasets")
http = PoliteSession()


def main():
    manifest = Manifest()
    for source, d in DATASETS.items():
        for f in d["files"]:
            rid = f"{source}:{d['sha'][:8]}/{f}"
            if manifest.have(rid):
                continue
            url = f"https://huggingface.co/datasets/{d['repo']}/resolve/{d['sha']}/{f}"
            r = http.get(url, timeout=300)
            if r.status_code != 200:
                log.error(f"HTTP {r.status_code} {url}")
                continue
            path = RAW / source / d["sha"][:8] / f
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(r.content)
            manifest.add({
                "id": rid, "source": source, "doc_type": "benchmark_seed", "title": f"{d['repo']} | {f}", "lang": None,
                "url": url, "retrieved_at": now_iso(), "sha256": sha256_bytes(r.content),
                "path_raw": str(path.relative_to(ROOT)), "path_text": None, "sr_number": None, "valid_from": None,
                "valid_to": None, "date_published": None, "licence_note": d["licence"], "parent_id": f"{source}:{d['sha'][:8]}",
            })
            log.info(f"{source} {len(r.content) / 1e6:.2f} MB {f}")
    log.info("hf_datasets finished")


if __name__ == "__main__":
    main()
