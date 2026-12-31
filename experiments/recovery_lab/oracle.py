"""Independent journal for one initial revision. No Django or backend imports."""

from dataclasses import dataclass, field

Location = tuple[str, str]


@dataclass
class Journal:
    tenant: str
    payload: bytes
    attempted: bool = False
    cancelled: bool = False
    published: bool = False
    withdrawn: bool = False
    retained: bool = False
    holds: set[str] = field(default_factory=set)
    receipts: set[Location] = field(default_factory=set)
    primary: Location | None = None

    def begin(self) -> None:
        assert not self.attempted and not self.cancelled
        self.attempted = True

    def receive(self, location: Location) -> None:
        assert self.attempted
        self.receipts.add(location)

    def publish(self, location: Location, content: bytes) -> None:
        assert self.attempted and not self.cancelled and not self.withdrawn
        assert content == self.payload
        assert self.primary in (None, location)
        self.published = True
        self.primary = location

    def promote(self, location: Location, content: bytes) -> None:
        assert self.published and not self.withdrawn
        assert location in self.receipts and content == self.payload
        self.primary = location

    def can_withdraw(self) -> bool:
        return self.published and not (self.withdrawn or self.holds or self.retained)

    def check(
        self,
        counts: tuple[int, int, int],
        tracked: set[Location],
        actual: Location,
        visible: bytes | None,
        intact: bool = True,
    ) -> None:
        assert counts == (int(self.published),) * 3, "head/revision/event"
        assert self.receipts <= tracked, "lost receipt"
        if self.published:
            assert actual == self.primary, "placement"
        expected = (
            self.payload if self.published and intact and not self.withdrawn else None
        )
        assert visible == expected, "visibility"
