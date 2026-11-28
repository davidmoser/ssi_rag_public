"""Create or update the public copy of this repository: uv run publish_public.py [dest] [--push]

Copies an allowlist of tracked files, byte for byte as committed at HEAD, into dest (default ../ssi_rag_public).
dest is a git repository of its own: the first run creates it, later runs replace its tracked files with the
current allowlist and commit the difference ("Sync with ssi_rag <commit>"). Every copied file is checked to be
identical to HEAD here. Nothing outside the allowlist is copied (no exam items, corpus or run logs).

--push  pushes dest to its remote 'origin' (create the GitHub repository and add the remote once by hand).
Needs a clean working tree here, so the copy is exactly a commit you can point to.
"""
import argparse
import fnmatch
import io
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

SRC = Path(__file__).resolve().parent

# Patterns match at their own depth only: "bot/*.py" matches bot/ask.py, not bot/sources/law.py.
INCLUDE = [
    "README.md", "JOURNAL.md", "LICENSE", ".gitignore", ".python-version", "pyproject.toml", "uv.lock",
    "publish_public.py",
    "results/*",
    "collectors/*",
    "bot/*.py", "bot/README.md", "bot/configs/*.yaml", "bot/corpus/*.py", "bot/sources/*.py", "bot/sources/*.yaml",
    "bot/logic/*.py", "bot/logic/el/*.py", "bot/logic/el/README.md",
    "benchmark/*.py", "benchmark/README.md", "benchmark/RESULTS.md",
    "benchmark/analysis/*.py", "benchmark/analysis/README.md", "benchmark/analysis/*/results*.md",
    "meta/*.yaml", "meta/*.jsonl",
]
EXCLUDE = [
    "bot/logic/el/cases.py",   # facts and official solution values of the FEAS EL papers 2021-2024
]


def git(*args, cwd=SRC, text=True):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=text, check=True).stdout


def matches(path, patterns):
    return any(fnmatch.fnmatchcase(path, p) and path.count("/") == p.count("/") for p in patterns)


def blobs(cwd, paths=None):
    """path -> (mode, blob hash) at HEAD."""
    out = {}
    for line in git("ls-tree", "-r", "HEAD", cwd=cwd).splitlines():
        meta, path = line.split("\t", 1)
        mode, _, sha = meta.split()
        if paths is None or path in paths:
            out[path] = (mode, sha)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dest", nargs="?", default=str(SRC.parent / "ssi_rag_public"))
    ap.add_argument("--push", action="store_true")
    args = ap.parse_args()
    dest = Path(args.dest).resolve()

    if git("status", "--porcelain").strip():
        sys.exit("ssi_rag has uncommitted changes: commit first, so the public copy matches a commit")
    head, subject = git("log", "-1", "--format=%h%n%s").splitlines()
    files = sorted(p for p in git("ls-tree", "-r", "--name-only", "HEAD").splitlines()
                   if matches(p, INCLUDE) and not matches(p, EXCLUDE))

    if not dest.exists():
        dest.mkdir(parents=True)
        git("init", "-q", "-b", "master", cwd=dest)
    elif not (dest / ".git").is_dir():
        sys.exit(f"{dest} exists and is not a git repository: not touching it")
    else:
        if git("status", "--porcelain", cwd=dest).strip():
            sys.exit(f"{dest} has uncommitted changes: it is generated, clean it up first")
        for p in git("ls-files", cwd=dest).splitlines():   # drop everything tracked, the allowlist comes back below
            (dest / p).unlink()
        for d in sorted((d for d in dest.rglob("*") if d.is_dir() and ".git" not in d.parts), reverse=True):
            if not any(d.iterdir()):
                d.rmdir()

    archive = subprocess.run(["git", "archive", "--format=tar", "HEAD", "--", *files], cwd=SRC,
                             capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(dest, filter="tar")

    git("add", "-A", cwd=dest)
    if not git("status", "--porcelain", cwd=dest).strip():
        print(f"{dest}: already identical to ssi_rag {head}, nothing to commit")
    else:
        first = subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=dest, capture_output=True).returncode
        msg = (f"SSI RAG: code, source inventories and write-up (ssi_rag {head})" if first
               else f"Sync with ssi_rag {head}: {subject}")
        git("commit", "-q", "-m", msg, cwd=dest)
        print(f"{dest}: committed {msg!r}")

    # Every public file must be the same blob, with the same mode, as at HEAD here, and nothing else may be tracked.
    want, have = blobs(SRC, set(files)), blobs(dest)
    if want != have:
        diff = sorted(set(want.items()) ^ set(have.items()))
        sys.exit(f"public copy differs from ssi_rag HEAD: {diff[:10]}")
    print(f"{len(files)} files, all identical to ssi_rag {head}")

    if args.push:
        print(git("push", "-u", "origin", "master", cwd=dest) or "pushed")


if __name__ == "__main__":
    main()
