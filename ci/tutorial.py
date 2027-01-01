"""Run the published tutorial using just the installed wheel."""

import re
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
standalone = sys.argv[1:] == ["--standalone"]
doc = root / "docs" / ("standalone.md" if standalone else "getting-started.md")
code = re.findall(r"^```python\n(.*?)^```", doc.read_text(), re.M | re.S)
if len(code) < (2 if standalone else 3) or sys.flags.optimize:
    raise SystemExit("Expected executable tutorial with assertions enabled")
for page in [root / "README.md", *doc.parent.glob("*.md")]:
    for url in re.findall(r"\]\(([^)]+)\)", page.read_text()):
        if "://" not in url and not (page.parent / url.split("#")[0]).exists():
            raise SystemExit(f"Broken link in {page.name}: {url}")
subprocess.run([sys.executable, "-I", "-c", "\n".join(code)], check=True)
