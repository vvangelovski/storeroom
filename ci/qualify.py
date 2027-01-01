"""Small offline checks against a byte-list model. Run from an isolated install."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

from storeroom.core import Conflict
from storeroom.core.repository import LocalRepository, SchemaError
from storeroom.core.transfers import Grant, Transfers

type Edit = tuple[str, int, bytes | int]
TRACE: tuple[Edit, ...] = (
    ("first", 0, b"7 mm"),
    ("next", 1, b"8 mm"),
    ("first", 0, b"7 mm"),
    ("late", 1, b"9 mm"),
    ("copy", 2, 1),
    ("copy", 2, b"7 mm"),
    ("copy", 2, 1),
    ("first", 3, b"7 mm"),
    ("bad", 3, 4),
    ("empty", 3, b""),
)


def reference(edits: tuple[Edit, ...]) -> Iterator[tuple[int | str, tuple[bytes, ...]]]:
    """Evaluate the valid-input subset without calling any storage code."""
    rows: list[bytes] = []
    accepted: list[Edit] = []
    for edit in edits:
        token, base, value = edit
        outcome: int | str
        if isinstance(value, int) and not 1 <= value <= len(rows):
            outcome = "missing"
        elif edit in accepted:
            outcome = accepted.index(edit) + 1
        elif base != len(rows) or any(t == token for t, _, _ in accepted):
            outcome = "conflict"
        else:
            rows.append(rows[value - 1] if isinstance(value, int) else value)
            accepted.append(edit)
            outcome = len(rows)
        yield outcome, tuple(rows)


def history(repo: LocalRepository) -> tuple[bytes, ...]:
    note = repo.load("farm", "rain")
    return tuple(note.read(i) for i in reversed(note.history()))


def compare(path: Path) -> None:
    for edit, want in zip(TRACE, reference(TRACE), strict=True):
        token, base, value = edit
        repo = LocalRepository(path)
        outcome: int | str
        try:
            if isinstance(value, int):
                outcome = repo.restore(
                    "farm", "rain", value, request=token, expected=base
                )
            else:
                outcome = repo.publish(
                    "farm", "rain", value, request=token, expected=base
                )
        except Conflict:
            outcome = "conflict"
        except LookupError:
            outcome = "missing"
        if (outcome, history(LocalRepository(path))) != want:
            raise AssertionError(f"Trace mismatch at {edit}")


@contextmanager
def refused(error: type[Exception]) -> Iterator[None]:
    try:
        yield
    except error:
        return
    raise AssertionError(f"Expected {error.__name__}")


def rehearse(path: Path) -> None:
    copy = copytree(path, path.with_name(path.name + "-copy"))
    original = LocalRepository(path)
    before = history(original)
    version = original.version
    repo = LocalRepository(copy)
    if version == 3:
        with refused(SchemaError):
            repo.migrate(2)
    else:
        repo.migrate(3 - version)
        check_copy(copy, 3 - version, before)
        repo.migrate(version)
    check_copy(copy, version, before)
    if original.version != version or history(original) != before:
        raise AssertionError("Original changed")


def check_copy(path: Path, version: int, before: tuple[bytes, ...]) -> None:
    repo = LocalRepository(path)
    replay = repo.restore("farm", "rain", 1, request="copy", expected=2)
    if repo.version != version or replay != 3 or history(repo) != before:
        raise AssertionError("Migration changed history or receipt")


def boundaries(path: Path) -> None:
    repo = LocalRepository(path)
    service = Transfers(
        repo, path.parent / (path.name + ".db"), quota=64, clock=lambda: 10
    )
    read = Grant("farm", "rain", "read", 11)
    if service.preview(read, "farm", "rain", 1) != "7 mm":
        raise AssertionError("Authorized preview failed")
    for grant in (
        Grant("other", "rain", "read", 11),
        Grant("farm", "wind", "read", 11),
        Grant("farm", "rain", "upload", 11),
        Grant("farm", "rain", "read", 10),
    ):
        with refused(PermissionError):
            service.preview(grant, "farm", "rain", 1)


class Meter(LocalRepository):
    reads = 0

    def _read(self, name: str, size: int, digest: str) -> bytes:
        self.reads += 1
        return super()._read(name, size, digest)


def budget(path: Path) -> tuple[int, int]:
    repo = Meter(path)
    for i in range(8):
        repo.publish("farm", "wind", b"west", request=str(i), expected=i)
    writes = repo.reads
    repo.reads = 0
    note = repo.load("farm", "wind")
    if note.head != 8 or note.read(8) != b"west" or writes > 28 or repo.reads > 8:
        raise AssertionError("History or payload read budget changed")
    return writes, repo.reads


def matrix() -> None:
    with TemporaryDirectory() as work:
        for version in (1, 2, 3):
            path = Path(work) / str(version)
            repo = LocalRepository.create(path, deduplicate=version == 3)
            if version == 1:
                repo.migrate(1)
            if repo.version != version:
                raise AssertionError("Unexpected schema")
            compare(path)
            rehearse(path)
            boundaries(path)
            print("schema", version, "trace, migration and grants passed")
            if version == 2:
                print("payload reads", *budget(path))
    print("Local checks passed. Release held. Providers unverified.")


if __name__ == "__main__":
    matrix()
