"""Render pages of a FEAS exam PDF (read from the zip in raw/) as PNG, to look at tables and ticks.

Usage: uv run collectors/feas_render.py <lang> <year> <pdf file name> <page>[,<page>...] <out dir>
       e.g. uv run collectors/feas_render.py de 2025 1_BP_2025_AVS_Solutions_DE.pdf 3,4 /tmp/x
Writes <out dir>/<pdf stem>-p<page>.png (100 dpi).
"""
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import ROOT, Manifest

SOURCE = "feas_exams"


def main(lang: str, year: str, name: str, pages: str, outdir: str):
    rec = next(r for r in Manifest().by_id.values() if r["source"] == SOURCE and r["lang"] == lang
               and r["id"].startswith(f"{SOURCE}:fachausweis/") and (r["date_published"] or "").startswith(year)
               and not r["id"].endswith("2018-IT_V2.zip"))
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(ROOT / rec["path_raw"]) as z:
        info = next(i for i in z.infolist() if Path(i.filename).name == name)
        with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
            tmp.write(z.read(info))
            tmp.flush()
            for p in pages.split(","):
                prefix = out / f"{Path(name).stem}-p{int(p):02d}"
                subprocess.run(["pdftoppm", "-f", p, "-l", p, "-r", "100", "-png", "-singlefile", tmp.name, str(prefix)],
                               check=True)
                print(f"{prefix}.png")


if __name__ == "__main__":
    main(*sys.argv[1:6])
