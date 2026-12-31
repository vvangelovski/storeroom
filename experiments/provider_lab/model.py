"""Tiny hypothetical version log, independent of Django."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Profile:
    adapter: str
    conditional: bool

    @property
    def pinned(self) -> bool:
        return bool(self.adapter)


PROFILES = {
    "s3": Profile("S3", True),
    "r2": Profile("", True),
    "azure": Profile("Azure", True),
    "gcs": Profile("GCS", True),
    "minio": Profile("Compatible", True),
    "rustfs": Profile("Compatible", True),
    "local": Profile("", False),
    "generic": Profile("", False),
}


class Precondition(Exception):
    pass


@dataclass
class Store:
    history: dict[str, list[bytes]] = field(default_factory=dict)
    ignore_condition: bool = False

    def put(self, key: str, data: bytes, expected: int | None = None) -> int:
        # 0 denotes create only, positive numbers denote compare and replace.
        latest = len(self.history.get(key, []))
        if expected is not None and latest != expected and not self.ignore_condition:
            raise Precondition
        self.history.setdefault(key, []).append(data)
        return latest + 1

    def get(self, key: str, version: int | None = None) -> bytes:
        versions = self.history.get(key, [])
        index = len(versions) if version is None else version
        if not 1 <= index <= len(versions):
            raise FileNotFoundError
        return versions[index - 1]


def conditional_contract(store: Store) -> None:
    assert store.put("k", b"a", 0) == 1
    for stale in (0, 1):
        try:
            store.put("k", b"x", stale)
        except Precondition:
            pass
        else:
            raise AssertionError("accepted stale write")
        if stale == 0:
            assert store.get("k") == b"a"
            assert store.put("k", b"b", 1) == 2
    assert store.history == {"k": [b"a", b"b"]}
