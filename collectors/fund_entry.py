"""Replace one fund's entry in meta/pension_funds.yaml with the YAML text in a file, under a file lock.

For parallel agents: each writes its fund entry once, when done. The new text must be a complete list item starting
with "  - id: <fund_id>" (2-space indent, like the other entries). Comments elsewhere in the file are kept.
The result is checked with yaml.safe_load before it is written; on error nothing changes.

Usage: uv run collectors/fund_entry.py <fund_id> <entry.yaml>
"""
import fcntl
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
from common import META

FUNDS = META / "pension_funds.yaml"


def main(fund: str, entry_file: str):
    new = Path(entry_file).read_text().rstrip() + "\n"
    if not new.startswith(f"  - id: {fund}\n"):
        sys.exit(f"entry must start with '  - id: {fund}'")
    with open(META / ".pension_funds.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        s = FUNDS.read_text()
        m = re.search(rf"^  - id: {re.escape(fund)}\n.*?(?=^  - id: |^# |^candidates:|\Z)", s, re.S | re.M)
        if not m:
            sys.exit(f"fund {fund} not found in {FUNDS}")
        out = s[:m.start()] + new + "\n" + s[m.end():]
        data = yaml.safe_load(out)
        assert sum(f["id"] == fund for f in data["funds"]) == 1
        FUNDS.write_text(out)
    print(f"updated {fund} in {FUNDS.name}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
