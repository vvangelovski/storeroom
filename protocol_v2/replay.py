"""Portable, bounded data replay against the local frozen corpus."""

import json
import sys
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from .verify import Record, verify

LOCAL = Path(__file__).with_name("export.json")


def canonical(data: object) -> bytes:
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def oracle(row: Record) -> tuple[bool, str]:
    # Separate prefix oracle for the ten cases. No case names or supplied labels.
    r = {"tenant": "east", "op": "r1", "revision": 1, "pin": "alpha"}
    settled = {"seq": 1, "kind": "settle", "receipt": r}
    undo = {"seq": 2, "kind": "compensate", "receipt": r}
    history = row["history"]
    historical = bool(history) and canonical(history[0]) == canonical(settled)
    prefixes = [canonical(x) for x in ([], [settled], [settled, undo])]
    if canonical(history) not in prefixes or row["artifact"] not in (None, "alpha"):
        return historical, "conflict"
    if not historical or row["tip"] != len(history):
        return historical, "unknown"
    if len(history) == 2:
        return historical, "reversed"
    return historical, "active" if row["artifact"] else "unknown"


def reject(raw: bytes) -> None:
    try:
        verify(raw)
    except ValueError:
        return
    raise AssertionError("accepted mutation " + sha256(raw).hexdigest())


def challenge(rows: list[Record]) -> int:
    count = 0
    for i, r in enumerate(rows):
        reject(canonical(rows[:i] + rows[i + 1 :]))
        reject(canonical(rows + [r]))
        count += 2
        for key in r:
            copy = deepcopy(rows)
            del copy[i][key]
            reject(canonical(copy))
            count += 1
        for change in (
            {"current": "active" if r["current"] != "active" else "reversed"},
            {"historical": not r["historical"]},
            {"historical": int(r["historical"])},
            {"tip": True},
            {"extra": 0},
        ):
            copy = deepcopy(rows)
            copy[i].update(change)
            reject(canonical(copy))
            count += 1
        for j in range(len(r["history"])):
            for change in (
                {"tenant": "north"},
                {"pin": "beta"},
                {"revision": True},
                {"op": "r9"},
            ):
                copy = deepcopy(rows)
                copy[i]["history"][j]["receipt"].update(change)
                copy[i]["historical"], copy[i]["current"] = oracle(copy[i])
                reject(canonical(copy))
                count += 1
    table = {r["case"]: r for r in deepcopy(rows)}
    # Coordinated truncation rewrites tip and verdict to plausible values.
    table["undone"].update(history=table["live"]["history"], tip=1, current="active")
    reject(canonical(list(table.values())))
    table = {r["case"]: r for r in deepcopy(rows)}
    table["foreign"]["history"], table["removed"]["history"] = (
        table["removed"]["history"],
        table["foreign"]["history"],
    )
    reject(canonical(list(table.values())))
    raw = canonical(rows)
    for attack in [
        raw.replace(b'"seq":1', b'"seq":1.0', 1),
        raw.replace(b'"op":', rb'"\u006fp":"x","op":', 1),
        raw + b"{}",
        raw + b" " * 65536,
    ]:
        reject(attack)
    return count + 6


def replay(path: Path) -> tuple[bytes, int]:
    with path.open("rb") as f:
        raw = f.read(65536)
    actual = verify(raw)
    rows = json.loads(raw)
    independent = {r["case"]: oracle(r) for r in rows}
    if actual != independent or verify(canonical(rows[::-1])) != actual:
        raise AssertionError("oracle disagreement")
    return canonical(sorted(rows, key=lambda r: r["case"])), challenge(rows)


if __name__ == "__main__":
    baseline, count = replay(LOCAL)
    print("local normalized", sha256(baseline).hexdigest(), "rejected", count)
    for arg in sys.argv[1:]:
        data, n = replay(Path(arg))
        if data != baseline or n != count:
            raise AssertionError("corpus mismatch")
        print(Path(arg).name, "normalized", sha256(data).hexdigest(), "rejected", n)
