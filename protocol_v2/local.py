"""One fixed synthetic stream. All participants serialize on the witness file."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

from .verify import Record, evaluate, unique


class Blocked(Exception):
    pass


def receipt() -> Record:
    return {"tenant": "east", "op": "r1", "revision": 1, "pin": "alpha"}


def fingerprint(history: list[Record]) -> str:
    return sha256(
        json.dumps(history, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class Fixture:
    def __init__(self, root: Path, *, create: bool = False):
        names = ("witness.db", "history.db", "artifact.db")
        if any((root / name).exists() == create for name in names):
            raise Blocked
        self.w, self.h, self.a = [
            sqlite3.connect(root / name, timeout=2) for name in names
        ]
        for c in (self.w, self.h, self.a):
            c.execute("PRAGMA synchronous=FULL")
        if create:
            self.w.execute("CREATE TABLE state(tip INTEGER,root TEXT,busy INTEGER)")
            self.h.execute("CREATE TABLE log(seq INTEGER PRIMARY KEY, entry TEXT)")
            self.a.execute("CREATE TABLE payload(id INTEGER PRIMARY KEY,data BLOB)")
            # Provision once offline. Fence the one permitted operation first.
            with self.w:
                self.w.execute("INSERT INTO state VALUES(0,?,1)", (fingerprint([]),))
            with self.a:
                self.a.execute("INSERT INTO payload VALUES(1,?)", (b"alpha",))
            self._finish(1, "settle")

    def close(self) -> None:
        for c in (self.w, self.h, self.a):
            c.close()

    @contextmanager
    def _lock(self) -> Iterator[None]:
        with self.w:
            self.w.execute("BEGIN IMMEDIATE")
            yield

    def _finish(self, n: int, kind: str) -> None:
        with self._lock():
            tip, root, busy = self.state()
            history = self.history()
            if (
                busy != 1
                or tip != n - 1
                or fingerprint(history) != root
                or len(history) != tip
            ):
                raise Blocked
            item = dict(seq=n, kind=kind, receipt=receipt())
            with self.h:
                self.h.execute("INSERT INTO log VALUES(?,?)", (n, json.dumps(item)))
            self.w.execute(
                "UPDATE state SET tip=?,root=?,busy=0",
                (n, fingerprint(history + [item])),
            )

    def state(self) -> tuple[int, str, int]:
        rows = self.w.execute("SELECT * FROM state").fetchall()
        if len(rows) != 1:
            raise Blocked
        tip, root, busy = rows[0]
        # A missing marker is not evidence that the final commit completed.
        if (
            type(tip) is not int
            or tip not in (0, 1, 2)
            or type(root) is not str
            or type(busy) is not int
            or busy not in (0, 1)
        ):
            raise Blocked
        return tip, root, busy

    def history(self) -> list[Record]:
        result = []
        for n, raw in self.h.execute("SELECT seq,entry FROM log ORDER BY seq"):
            if type(raw) is not str:
                raise Blocked
            try:
                row = json.loads(raw, object_pairs_hook=unique)
            except (ValueError, RecursionError) as error:
                raise Blocked from error
            if (
                type(row) is not dict
                or type(row.get("seq")) is not int
                or row["seq"] != n
            ):
                raise Blocked
            result.append(row)
        return result

    def _current(self) -> tuple[str, bytes | None]:
        tip, root, busy = self.state()
        history = self.history()
        if busy or len(history) != tip or fingerprint(history) != root:
            raise Blocked
        row = self.a.execute("SELECT data FROM payload WHERE id=1").fetchone()
        data = row[0] if row else None
        if data is not None and data != b"alpha":
            raise Blocked
        _, status = evaluate(
            receipt(), history, tip, "alpha" if data is not None else None
        )
        if status not in ("active", "reversed"):
            raise Blocked
        return status, data

    def status(self) -> str:
        with self._lock():
            return self._current()[0]

    def read(self) -> bytes:
        with self._lock():
            status, data = self._current()
            if status != "active" or data is None:
                raise Blocked
            return bytes(data)

    def retry(self, r: Record, data: bytes) -> Record:
        """Acknowledge the original settlement only. Never publish from retry."""
        with self._lock():
            self._current()
            if (
                json.dumps(r, sort_keys=True) != json.dumps(receipt(), sort_keys=True)
                or data != b"alpha"
            ):
                raise Blocked
            return receipt()

    def compensate(self) -> str:
        with self._lock():
            if self._current()[0] == "reversed":
                return "replay"
            self.w.execute("UPDATE state SET busy=1")
        self._finish(2, "compensate")
        return "appended"
