"""Small, serial, application-authorized transfers over a local repository."""

import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from difflib import unified_diff
from pathlib import Path
from typing import Literal

from . import Conflict, Unverified, matches_content, validate_upload
from ._validation import identifiers
from .repository import Repository, _check_database


class QuotaExceeded(Exception):
    """Tenant reservation limit reached."""


@dataclass(frozen=True)
class Upload:
    tenant: str
    key: str
    request: str
    expected: int
    size: int
    digest: str

    def __post_init__(self) -> None:
        validate_upload(
            tenant=self.tenant,
            key=self.key,
            request=self.request,
            expected=self.expected,
            size=self.size,
            digest=self.digest,
        )

    @property
    def identity(self) -> tuple[str, str, str]:
        return self.tenant, self.key, self.request


@dataclass(frozen=True)
class Grant:
    """Trusted application context. Never deserialize from the request."""

    tenant: str
    key: str
    action: Literal["upload", "read"]
    expires: int

    def check(self, tenant: str, key: str, action: str, now: float) -> None:
        if (
            (self.tenant, self.key, self.action) != (tenant, key, action)
            or type(self.expires) is not int
            or not now < self.expires
        ):
            raise PermissionError("Expired or out of scope")


def _text(data: bytes) -> str:
    if len(data) > 4096:
        raise ValueError("Text preview too large")
    text = data.decode("utf-8")
    if any(not c.isprintable() and c not in "\n\t" for c in text):
        raise ValueError("Unsafe text controls")
    return text


class Transfers:
    """Use one private staging database per repository."""

    def __init__(
        self,
        repository: Repository,
        path: Path,
        *,
        quota: int,
        sessions: int = 16,
        clock: Callable[[], float] = time.time,
    ):
        if (
            type(quota) is not int
            or quota < 0
            or type(sessions) is not int
            or sessions < 1
        ):
            raise ValueError("Invalid limits")
        self.repository = repository
        self.path = path
        self.quota = quota
        self.sessions = sessions
        self.clock = clock
        _check_database(path)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS uploads(
            tenant TEXT, name TEXT, token TEXT, base INTEGER, size INTEGER,
            digest TEXT, data BLOB, revision INTEGER, PRIMARY KEY(tenant,name,token))""")

    def exchange(
        self,
        grant: Grant,
        upload: Upload,
        operation: Literal["resume", "append", "finish", "discard"],
        *,
        offset: int = 0,
        block: bytes = b"",
    ) -> dict[str, int]:
        """Resume before sending more bytes, including after an uncertain reply."""
        scope = upload.identity
        grant.check(upload.tenant, upload.key, "upload", self.clock())
        if (
            operation not in ("resume", "append", "finish", "discard")
            or type(offset) is not int
            or offset < 0
            or type(block) is not bytes
            or (operation != "append" and (offset or block))
        ):
            raise ValueError("Invalid transfer operation")
        where = " WHERE tenant=? AND name=? AND token=?"
        intent = (upload.expected, upload.size, upload.digest)
        _check_database(self.path)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT base,size,digest,data,revision FROM uploads" + where, scope
            ).fetchone()
            if row is None:
                if operation != "resume":
                    raise LookupError("Resume first")
                count, total = db.execute(
                    "SELECT count(*),coalesce(sum(size),0) FROM uploads WHERE tenant=? AND revision IS NULL",
                    (upload.tenant,),
                ).fetchone()
                if count >= self.sessions or total + upload.size > self.quota:
                    raise QuotaExceeded
                db.execute(
                    "INSERT INTO uploads VALUES(?,?,?,?,?,?,?,NULL)",
                    (*scope, *intent, b""),
                )
                return {"offset": 0}
            if row[:3] != intent:
                raise Conflict("Changed upload intent")
            data, revision = row[3:]
            if revision is not None:
                if operation in ("append", "discard"):
                    raise Conflict("Already published")
                return {"offset": upload.size, "revision": revision}
            if operation == "discard":
                db.execute("DELETE FROM uploads" + where, scope)
                return {}
            if operation == "append":
                if offset != len(data):
                    raise Conflict("Resume to check offset")
                if not block or len(data) + len(block) > upload.size:
                    raise ValueError("Invalid block length")
                data += block
                db.execute("UPDATE uploads SET data=?" + where, (data, *scope))
            if operation == "finish":
                if not matches_content(data, size=upload.size, digest=upload.digest):
                    raise Unverified("Incomplete or corrupt upload")
                grant.check(upload.tenant, upload.key, "upload", self.clock())
                revision = self.repository.publish(
                    upload.tenant,
                    upload.key,
                    data,
                    request=upload.request,
                    expected=upload.expected,
                )
                db.execute(
                    "UPDATE uploads SET data=NULL,revision=?" + where,
                    (revision, *scope),
                )
                return {"offset": upload.size, "revision": revision}
            return {"offset": len(data)}

    def preview(self, grant: Grant, tenant: str, key: str, number: int) -> str:
        identifiers(tenant, key)
        grant.check(tenant, key, "read", self.clock())
        return _text(self.repository.load(tenant, key).read(number))

    def compare(
        self, grant: Grant, tenant: str, key: str, before: int, after: int
    ) -> str:
        left = self.preview(grant, tenant, key, before)
        right = self.preview(grant, tenant, key, after)
        return "\n".join(
            unified_diff(
                left.split("\n"),
                right.split("\n"),
                str(before),
                str(after),
                lineterm="",
            )
        )
