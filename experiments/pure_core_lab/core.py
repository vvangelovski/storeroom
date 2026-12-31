"""Small single-owner reference for the proposed storeroom.core."""

from hashlib import sha256
from pathlib import Path
from typing import Protocol


class Conflict(Exception):
    pass


class Unverified(Exception):
    pass


class Policy(Protocol):
    def __call__(self, tenant: str, key: str, action: str, number: int, /) -> bool: ...


class Artifacts(Protocol):
    def publish(
        self, t: str, k: str, request: str, expected: int, data: bytes
    ) -> int: ...
    def read(self, t: str, k: str, n: int) -> bytes: ...
    def restore(self, t: str, k: str, request: str, expected: int, n: int) -> int: ...
    def history(self, t: str, k: str) -> list[int]: ...


def identifiers(*values: str) -> None:
    for value in values:
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > 128
            or "\0" in value
        ):
            raise ValueError("Invalid identifier")


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


class Archive:
    def __init__(self, path: Path, policy: Policy):
        import sqlite3

        self.policy = policy
        self.db = sqlite3.connect(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS revisions(
        tenant TEXT, name TEXT, n INTEGER, request TEXT, source INTEGER,
        size INTEGER, digest TEXT, data BLOB, PRIMARY KEY(tenant,name,n),
        UNIQUE(tenant,name,request))""")

    def require(self, t: str, k: str, action: str, n: int) -> None:
        identifiers(t, k)
        if type(n) is not int or n < 0:
            raise ValueError
        if self.policy(t, k, action, n) is not True:
            raise PermissionError

    def history(self, t: str, k: str) -> list[int]:
        self.require(t, k, "list", 0)
        return [
            r[0]
            for r in self.db.execute(
                "SELECT n FROM revisions WHERE tenant=? AND name=? ORDER BY n DESC",
                (t, k),
            )
        ]

    def read(self, t: str, k: str, n: int) -> bytes:
        self.require(t, k, "read", n)
        row = self.db.execute(
            "SELECT size,digest,data FROM revisions WHERE tenant=? AND name=? AND n=?",
            (t, k, n),
        ).fetchone()
        if row is None:
            raise LookupError
        data: bytes = row[2]
        if (len(data), digest(data)) != row[:2]:
            raise Unverified
        return data

    def publish(self, t: str, k: str, request: str, expected: int, data: bytes) -> int:
        return self._append(t, k, request, expected, data, None)

    def restore(self, t: str, k: str, request: str, expected: int, n: int) -> int:
        return self._append(t, k, request, expected, self.read(t, k, n), n)

    def _append(
        self,
        t: str,
        k: str,
        request: str,
        expected: int,
        data: bytes,
        source: int | None,
    ) -> int:
        identifiers(request)
        self.require(t, k, "write", expected)
        intent = (source, len(data), digest(data))
        if self.db.in_transaction:
            raise RuntimeError
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute(
                "SELECT n,source,size,digest FROM revisions WHERE tenant=? AND name=? AND request=?",
                (t, k, request),
            ).fetchone()
            if row:
                if row[0] != expected + 1 or row[1:] != intent:
                    raise Conflict
                return int(row[0])
            head = self.db.execute(
                "SELECT coalesce(max(n),0) FROM revisions WHERE tenant=? AND name=?",
                (t, k),
            ).fetchone()[0]
            if head != expected:
                raise Conflict
            self.db.execute(
                "INSERT INTO revisions VALUES(?,?,?,?,?,?,?,?)",
                (t, k, expected + 1, request, *intent, data),
            )
            return expected + 1


def fuzzweave(store: Artifacts) -> bytes:
    """Synthetic bytes only. The artifact is never executed."""
    t, k = "lab", "Fuzzweave/case-7"
    store.publish(t, k, "seed", 0, b"AA")
    store.publish(t, k, "minimize", 1, b"A")
    n = store.restore(t, k, "recover", 2, 1)
    return store.read(t, k, n)


if __name__ == "__main__":
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as folder:
        archive = Archive(
            Path(folder) / "artifact.db", lambda t, k, action, n: t == "lab"
        )
        try:
            print(fuzzweave(archive), archive.history("lab", "Fuzzweave/case-7"))
        finally:
            archive.db.close()
