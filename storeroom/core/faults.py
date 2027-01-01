"""One-worker fault exercises. Only operate on a fresh synthetic store."""

import errno
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO

from . import Conflict
from .repository import LocalRepository


class DrillFailure(RuntimeError):
    """The fixture did not reach a required checkpoint."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise DrillFailure(message)


def _append(repo: LocalRepository, number: int) -> int:
    return repo.publish(
        "north",
        "rain",
        f"{number} mm".encode(),
        request=f"report-{number}",
        expected=number - 1,
    )


class _Short(LocalRepository):
    def _write_bytes(self, stream: BinaryIO, data: bytes) -> int:
        return stream.write(data[:1])


def _interrupt(repo: LocalRepository, number: int, code: int | None) -> None:
    try:
        _append(repo, number)
    except OSError as exc:
        if exc.errno != code or (
            code is None and str(exc) != "Incomplete revision write"
        ):
            raise
    else:
        raise DrillFailure("Interrupted write committed")


class _LostReply(TimeoutError):
    pass


def _deliver(repo: LocalRepository, number: int, *, drop: bool) -> int:
    receipt = _append(repo, number)
    if drop:
        raise _LostReply("Simulated lost reply")
    return receipt


def _retry(repo: LocalRepository, number: int) -> None:
    try:
        _deliver(repo, number, drop=True)
    except _LostReply:
        _require(_deliver(repo, number, drop=False) == number, "Replay changed receipt")
    else:
        raise DrillFailure("Missing timeout")


class _Full(_Short):
    def _write_bytes(self, stream: BinaryIO, data: bytes) -> int:
        super()._write_bytes(stream, data)
        raise OSError(errno.ENOSPC, "Simulated full disk")


def _recover_index(root: Path) -> None:
    # All handles closed, default rollback journal, no concurrent writers.
    index = root / "index.sqlite3"
    backup = root.parent / "backup"
    shutil.copyfile(index, backup)
    index.write_bytes(b"broken header" * 40)
    try:
        LocalRepository(root)
    except sqlite3.DatabaseError as exc:
        if exc.sqlite_errorcode != sqlite3.SQLITE_NOTADB:
            raise
    else:
        raise DrillFailure("Accepted damaged index")
    index.rename(root.parent / "damaged")
    backup.replace(index)
    _check_history(root, 2)


def _terminate(root: Path) -> None:
    child = """
import sys,os
sys.path.insert(0,sys.argv[1])
from storeroom.core.faults import LocalRepository,_append
class Interrupted(LocalRepository):
    def _write(self,data):
        super()._write(data)
        os._exit(73)
_append(Interrupted(sys.argv[2]),3)
"""
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-B",
            "-c",
            child,
            str(Path(__file__).resolve().parents[2]),
            str(root),
        ],
        timeout=10,
    )
    _require(result.returncode == 73, "Child missed durable file checkpoint")
    _check_history(root, 2)


def _contend(root: Path) -> None:
    writer = LocalRepository(root)
    stale = LocalRepository(root)
    head = stale.load("north", "rain").head
    with closing(
        sqlite3.connect(root / "index.sqlite3", autocommit=True, timeout=0)
    ) as db:
        with writer._transaction(write=True):
            try:
                db.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                    raise
            else:
                raise DrillFailure("Second writer acquired lock")
    _require(_append(writer, 3) == 3, "Writer did not recover")
    try:
        stale.publish("north", "rain", b"old", request="late", expected=head)
    except Conflict:
        return
    raise DrillFailure("Stale writer accepted")


def _check_history(root: Path, count: int) -> None:
    doc = LocalRepository(root).load("north", "rain")
    _require(doc.head == count, "Unexpected revision count")
    for number in range(1, count + 1):
        _require(doc.read(number) == f"{number} mm".encode(), "Changed rainfall record")


@dataclass(frozen=True)
class DrillReport:
    events: tuple[str, ...]
    revisions: int
    orphan_files: int
    orphan_bytes: int


def _inspect(root: Path, count: int, events: list[str]) -> DrillReport:
    with closing(sqlite3.connect(root / "index.sqlite3")) as db:
        _require(
            db.execute("PRAGMA integrity_check").fetchall() == [("ok",)],
            "SQLite integrity failure",
        )
        names = {row[0] for row in db.execute("SELECT file FROM revisions")}
    _require(len(names) == count, "Unexpected file references")
    _check_history(root, count)
    extras = [p for p in (root / "files").iterdir() if p.name not in names]
    return DrillReport(
        tuple(events), count, len(extras), sum(p.stat().st_size for p in extras)
    )


def run_drill(cycles: int = 3) -> DrillReport:
    """Rehearse recovery, then reopen and replay 1–12 small reports."""
    if type(cycles) is not int or not 1 <= cycles <= 12:
        raise ValueError("Expected 1 to 12 cycles")
    events = []
    with TemporaryDirectory() as temp:
        root = Path(temp) / "reports"
        _require(_append(LocalRepository.create(root), 1) == 1, "Initial write failed")
        _interrupt(_Short(root), 2, None)
        _check_history(root, 1)
        events.append("short write rejected")
        _retry(LocalRepository(root), 2)
        _check_history(root, 2)
        events.append("lost reply replayed")
        _interrupt(_Full(root), 3, errno.ENOSPC)
        _check_history(root, 2)
        events.append("full disk rolled back")
        _recover_index(root)
        events.append("index restored")
        _terminate(root)
        events.append("process exit recovered")
        _contend(root)
        events.append("busy and stale writers rejected")
        for number in range(4, 4 + cycles):
            _retry(LocalRepository(root), number)
            _check_history(root, number)
        report = _inspect(root, 3 + cycles, events)
        _require(
            (report.orphan_files, report.orphan_bytes) == (3, 6),
            "Unexpected orphan inventory",
        )
        return report
