"""Disposable race participant. The parent releases two pinned readers."""

import sys
from pathlib import Path

from .local import Blocked, Fixture

if __name__ == "__main__":
    store = Fixture(Path(sys.argv[1]))
    try:
        if store.read() != b"alpha":
            raise AssertionError
        print("active", flush=True)
        if input() != "go":
            raise RuntimeError
        try:
            print(store.compensate())
        except Blocked:
            print("blocked")
    finally:
        store.close()
