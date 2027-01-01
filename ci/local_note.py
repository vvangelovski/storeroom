"""Check the installed package against each local lesson in a fresh process."""

import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

docs = Path(__file__).resolve().parents[1] / "docs"
with TemporaryDirectory() as work:
    for page, outputs in (
        ("local-note.md", ["2 b'tea and rice'", "[3, 2, 1] b'tea' retry 2"]),
        ("local-guide.md", ["review 3 b'tea'", "1 b'tea'\n2 b'tea'"]),
        ("deduplication.md", ["12 64", "2 1\n3 1"]),
        ("blob-recovery.md", ["blocked 3", "lake 2\nhill 1"]),
        ("drill.md", None),
        ("drill-guide.md", None),
    ):
        lesson = (docs / page).read_text()
        if outputs is None:
            (expected_text,) = re.findall(r"```text\n(.*?)```", lesson, re.S)
            outputs = [expected_text.strip()]
        blocks = re.findall(r"^python -I - <<'PY'\n(.*?)^PY$", lesson, re.M | re.S)
        for code, expected in zip(blocks, outputs, strict=True):
            result = subprocess.check_output(
                [sys.executable, "-I", "-"], input=code, cwd=work, text=True, timeout=10
            )
            if result.strip() != expected:
                raise SystemExit(f"{page} unexpected output {result!r}")
            print(result, end="")
