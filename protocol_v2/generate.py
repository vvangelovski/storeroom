"""Transcribe the frozen predictions independently of the verifier."""

import json
from pathlib import Path
from typing import Any


def export() -> bytes:
    receipt = dict(tenant="east", op="r1", revision=1, pin="alpha")
    first = dict(seq=1, kind="settle", receipt=receipt)
    second = dict(seq=2, kind="compensate", receipt=receipt)
    live = [first]
    both = [first, second]
    rows = []

    def add(
        name: str,
        history: list[dict[str, Any]],
        tip: int | None,
        artifact: str | None,
        current: str,
    ) -> None:
        rows.append(
            dict(
                case=name,
                receipt=receipt,
                history=history,
                tip=tip,
                artifact=artifact,
                historical=bool(history),
                current=current,
            )
        )

    add("live", live, 1, "alpha", "active")
    add("undone", both, 2, "alpha", "reversed")
    add("removed", both, 2, None, "reversed")
    add("rollback", live, 2, "alpha", "unknown")
    add("unavailable", live, None, "alpha", "unknown")
    add("missing", live, 1, None, "unknown")
    add("replaced", live, 1, "beta", "conflict")
    add(
        "foreign",
        [first, second | {"receipt": receipt | {"tenant": "west"}}],
        2,
        "alpha",
        "conflict",
    )
    add("gap", [first, second | {"seq": 3}], 3, "alpha", "conflict")
    add("absent", [], 0, "alpha", "unknown")
    return (json.dumps(rows, sort_keys=True, indent=2) + "\n").encode()


if __name__ == "__main__":
    Path(__file__).with_name("export.json").write_bytes(export())
