"""Bounded read-only corpus verifier. No generator or library imports."""

import json
import sys
from pathlib import Path
from typing import Any

Record = dict[str, Any]


def require(ok: bool) -> None:
    if not ok:
        raise ValueError("invalid visibility corpus")


def unique(pairs: list[tuple[str, Any]]) -> Record:
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def valid_receipt(r: Any) -> bool:
    return (
        type(r) is dict
        and set(r) == {"tenant", "op", "revision", "pin"}
        and type(r["revision"]) is int
        and r["revision"] > 0
        and all(
            type(r[k]) is str and bool(r[k].strip()) for k in ("tenant", "op", "pin")
        )
    )


def evaluate(
    receipt: Record, history: list[Record], tip: int | None, artifact: str | None
) -> tuple[bool, str]:
    """Evaluate an observation, without inferring the integrity of its sources."""
    historical = False
    if not valid_receipt(receipt) or type(history) is not list:
        return False, "conflict"
    for index, row in enumerate(history, 1):
        if (
            index > 2
            or type(row) is not dict
            or set(row) != {"seq", "kind", "receipt"}
            or type(row["seq"]) is not int
            or row["seq"] != index
            or row["kind"] != ("settle" if index == 1 else "compensate")
            or not valid_receipt(row["receipt"])
            or row["receipt"] != receipt
        ):
            return historical, "conflict"
        historical = True
    if artifact is not None and artifact != receipt["pin"]:
        return historical, "conflict"
    if tip is not None and (type(tip) is not int or tip < len(history)):
        return historical, "conflict"
    if not historical or tip != len(history):
        return historical, "unknown"
    if tip == 2:
        return True, "reversed"
    return True, "active" if artifact is not None else "unknown"


# Case names bind observations, never verdicts. Tuple fields are
# (ordered sequence numbers, tip, artifact, compensation tenant).
SHAPES: dict[str, tuple[tuple[int, ...], int | None, str | None, str]] = {
    "live": ((1,), 1, "alpha", "east"),
    "undone": ((1, 2), 2, "alpha", "east"),
    "removed": ((1, 2), 2, None, "east"),
    "rollback": ((1,), 2, "alpha", "east"),
    "unavailable": ((1,), None, "alpha", "east"),
    "missing": ((1,), 1, None, "east"),
    "replaced": ((1,), 1, "beta", "east"),
    "foreign": ((1, 2), 2, "alpha", "west"),
    "gap": ((1, 3), 3, "alpha", "east"),
    "absent": ((), 0, "alpha", "east"),
}


def verify(raw: bytes) -> dict[str, tuple[bool, str]]:
    require(len(raw) < 65536)
    try:
        rows = json.loads(raw.decode("utf8"), object_pairs_hook=unique)
    except RecursionError as exc:
        raise ValueError("too deep") from exc
    require(type(rows) is list and len(rows) == len(SHAPES))
    results = {}
    for row in rows:
        require(
            type(row) is dict
            and set(row)
            == set("case receipt history tip artifact historical current".split())
        )
        name = row["case"]
        require(type(name) is str and name in SHAPES and name not in results)
        seq, tip, artifact, tenant = SHAPES[name]
        r = row["receipt"]
        require(
            valid_receipt(r)
            and r == {"tenant": "east", "op": "r1", "revision": 1, "pin": "alpha"}
        )
        require(
            type(row["tip"]) is type(tip)
            and row["tip"] == tip
            and row["artifact"] == artifact
        )
        history = row["history"]
        require(type(history) is list and len(history) == len(seq))
        for j, item in enumerate(history):
            expected = r if j == 0 else r | {"tenant": tenant}
            require(
                type(item) is dict
                and type(item.get("seq")) is int
                and valid_receipt(item.get("receipt"))
                and item
                == dict(seq=seq[j], kind=("settle", "compensate")[j], receipt=expected)
            )
        actual = evaluate(r, history, tip, artifact)
        require(row["historical"] is actual[0] and row["current"] == actual[1])
        results[name] = actual
    return results


if __name__ == "__main__":
    with Path(sys.argv[1]).open("rb") as f:
        print(verify(f.read(65536)))
