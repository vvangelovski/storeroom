"""Write and reopen a disposable packing list with just Python."""

from pathlib import Path
from tempfile import TemporaryDirectory

from storeroom.core.repository import LocalRepository


def main():
    with TemporaryDirectory() as work:
        path = Path(work) / "packing"
        store = LocalRepository.create(path)
        store.publish("north", "trip", b"tea", request="start", expected=0)
        store.publish("north", "trip", b"tea and rice", request="edit", expected=1)
        reopened = LocalRepository(path)
        retry = reopened.publish(
            "north", "trip", b"tea and rice", request="edit", expected=1
        )
        doc = reopened.load("north", "trip")
        if (retry, list(doc.history()), doc.read(1), doc.read(2)) != (
            2,
            [2, 1],
            b"tea",
            b"tea and rice",
        ):
            raise RuntimeError("Unexpected packing history")
        print("revision", retry, doc.read(retry).decode())


if __name__ == "__main__":
    main()
