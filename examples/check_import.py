"""Compare complete private JSONL inventories from a frozen migration."""

import json
import sys
from pathlib import Path


def inventory(path, verified):
    entries = {}
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            row = json.loads(line)
            identity = (row["tenant"], row["key"])
            if identity in entries:
                raise ValueError("Duplicate identity")
            if row["status"] != ("verified" if verified else "preview"):
                raise ValueError("Unexpected status")
            if verified and row["number"] != 1:
                raise ValueError("Unexpected revision")
            entries[identity] = (
                row["name"],
                row["size"],
                row["digest"],
                row["request"],
            )
    if not entries:
        raise ValueError("Empty inventory")
    return entries


def compare(preview, receipts):
    expected = inventory(preview, False)
    if expected != inventory(receipts, True):
        raise ValueError("Inventory changed or incomplete")
    return len(expected)


if __name__ == "__main__":
    print(compare(Path(sys.argv[1]), Path(sys.argv[2])), "orders match")
