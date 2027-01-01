"""Portable provenance for small collections of published bundles."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Self

from . import Conflict, Unverified
from ._validation import identifiers
from .bundles import Snapshot
from .content import ContentId

_LIMIT = 1024 * 1024
type Settings = tuple[tuple[str, str], ...]


def _labels(*values: str) -> None:
    identifiers(*values)
    for value in values:
        if not value.isprintable():
            raise ValueError("Expected printable metadata")


@dataclass(frozen=True, slots=True)
class Pin:
    name: str
    receipt: ContentId

    def __post_init__(self) -> None:
        _labels(self.name)
        if not isinstance(self.receipt, ContentId):
            raise ValueError("Missing run receipt")


def _settings(items: Settings) -> Settings:
    if type(items) is not tuple:
        raise ValueError("Expected a tuple of pairs")
    seen: set[str] = set()
    for pair in items:
        if type(pair) is not tuple or len(pair) != 2:
            raise ValueError("Expected a key and value")
        _labels(*pair)
        if pair[0] in seen:
            raise ValueError("Duplicate key")
        seen.add(pair[0])
    return tuple(sorted(items))


@dataclass(frozen=True, slots=True)
class Run:
    tenant: str
    name: str
    bundle: ContentId
    code: ContentId
    dependencies: Settings
    seed: int | None
    config: Settings
    parents: tuple[Pin, ...] = ()

    def __post_init__(self) -> None:
        _labels(self.tenant, self.name)
        if not isinstance(self.bundle, ContentId) or not isinstance(
            self.code, ContentId
        ):
            raise ValueError("Expected bundle and code receipts")
        if self.seed is not None and (
            type(self.seed) is not int or not 0 <= self.seed < 2**64
        ):
            raise ValueError("Expected unsigned 64-bit seed or None")
        if type(self.parents) is not tuple or not all(
            isinstance(p, Pin) for p in self.parents
        ):
            raise ValueError("Expected parent pins")
        names = {p.name for p in self.parents}
        if self.name in names or len(names) != len(self.parents):
            raise Conflict("Self or duplicate parent")
        object.__setattr__(
            self, "parents", tuple(sorted(self.parents, key=lambda p: p.name))
        )
        object.__setattr__(self, "dependencies", _settings(self.dependencies))
        object.__setattr__(self, "config", _settings(self.config))

    def encode(self) -> bytes:
        rows = [[p.name, p.receipt.size, p.receipt.digest] for p in self.parents]
        data = [
            1,
            self.tenant,
            self.name,
            [self.bundle.size, self.bundle.digest],
            [self.code.size, self.code.digest],
            self.dependencies,
            self.seed,
            self.config,
            rows,
        ]
        raw = json.dumps(data, separators=(",", ":")).encode("ascii")
        if len(raw) > _LIMIT:
            raise ValueError("Run too large")
        return raw

    @classmethod
    def decode(cls, raw: bytes) -> Self:
        if type(raw) is not bytes or len(raw) > _LIMIT:
            raise ValueError("Expected at most 1 MiB of bytes")
        try:
            version, tenant, name, bundle, code, deps, seed, config, parents = (
                json.loads(raw)
            )
            result = cls(
                tenant,
                name,
                ContentId(*bundle),
                ContentId(*code),
                tuple((k, v) for k, v in deps),
                seed,
                tuple((k, v) for k, v in config),
                tuple(Pin(n, ContentId(s, d)) for n, s, d in parents),
            )
            if version == 1 and result.encode() == raw:
                return result
        except (ValueError, TypeError, Conflict, RecursionError) as exc:
            raise ValueError("Invalid run manifest") from exc
        raise ValueError("Unsupported or noncanonical run")

    @property
    def pin(self) -> Pin:
        return Pin(self.name, ContentId.from_bytes(self.encode()))


class Collection:
    """A fixed allowlist supplied by trusted application code for one reader."""

    def __init__(self, tenant: str, records: Mapping[str, tuple[bytes, Path]]) -> None:
        _labels(tenant)
        self._tenant = tenant
        self._records = {
            name: (raw, path.absolute()) for name, (raw, path) in records.items()
        }

    def trace(self, root: Pin) -> tuple[Run, ...]:
        """Verify the complete ancestry before returning any records."""
        runs: dict[str, Run] = {}
        graph: TopologicalSorter[str] = TopologicalSorter()
        pending = [root.name]
        while pending:
            name = pending.pop()
            if name in runs:
                continue
            if name not in self._records:
                raise LookupError("Run unavailable")
            run = Run.decode(self._records[name][0])
            if run.tenant != self._tenant or run.name != name:
                raise LookupError("Run unavailable")
            runs[name] = run
            graph.add(name, *(p.name for p in run.parents))
            pending.extend(p.name for p in run.parents)
        try:
            order = tuple(graph.static_order())
        except CycleError:
            raise Conflict("Cyclic ancestry") from None
        pins = {name: run.pin for name, run in runs.items()}
        if pins[root.name] != root or any(
            pins[p.name] != p for run in runs.values() for p in run.parents
        ):
            raise Unverified("Run receipt mismatch")
        for name in order:
            Snapshot.open(self._records[name][1], self._tenant, runs[name].bundle)
        return tuple(runs[name] for name in order)

    def check_replay(self, root: Pin, actual: Run, output: Path) -> None:
        """Compare a caller's fresh run and independently reopen its output."""
        expected = self.trace(root)[-1]
        if actual != expected:
            raise Unverified("Replay differs")
        if output.samefile(self._records[root.name][1]):
            raise Conflict("Replay requires a separate bundle")
        Snapshot.open(output, self._tenant, expected.bundle)
