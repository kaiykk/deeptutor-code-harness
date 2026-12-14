"""Verify the source inventory against the vendored, unmodified snapshot."""
from pathlib import Path
import re

root = Path(__file__).resolve().parents[1]
rows = 0
symbols = 0
for line in (root / "docs/INTEGRATION_MAP.md").read_text().splitlines():
    if not line.startswith("| ") or line.startswith("| 路径"):
        continue
    _, path, names, _, _ = [entry.strip() for entry in line.split("|")]
    source = (root / "upstream/deeptutor" / path).read_text()
    rows += 1
    for name in names.split(", "):
        if not re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", source):
            raise SystemExit(f"Missing {name} in {path}")
        symbols += 1
if not rows:
    raise SystemExit("Missing source inventory")
print(f"Checked {rows} source rows and {symbols} symbols/literals")
