"""Extract complete, successful case IDs from one serial Django -v 2 transcript."""

import re
import sys
from pathlib import Path


def normalize(raw: str) -> str:
    ids = re.findall(
        r"\((experiments\.provider_lab\.cases\.\w+\.test_\w+)\)"
        r"(?:\n[^\n]*)? \.\.\. ok$",
        raw,
        re.MULTILINE,
    )
    total = re.search(r"^Ran (\d+) tests? in ", raw, re.MULTILINE)
    if (
        not total
        or not ids
        or len(ids) != int(total[1])
        or len(set(ids)) != len(ids)
        or "OK" not in raw.splitlines()
    ):
        raise ValueError("Incomplete, duplicate, skipped or failing cases")
    return "".join(f"{key} ok\n" for key in sorted(ids))


if __name__ == "__main__":
    sys.stdout.write(normalize(Path(sys.argv[1]).read_text()))
