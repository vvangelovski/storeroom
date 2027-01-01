"""Small serial checkout benchmark. All writes go into fresh temporary trees."""

import json
import os
import platform
import shutil
import sqlite3
import tracemalloc
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from storeroom.core.content import ContentId
from storeroom.core.repository import LocalRepository

CASES = {"tiny": (16, 64, 16), "unique": (8, 131072, 8), "repeat": (8, 131072, 1)}


def workload(case: str) -> list[bytes]:
    count, size, distinct = CASES[case]
    return [bytes([i % distinct]) * size for i in range(count)]


def timed[T](operation: Callable[[], T]) -> tuple[int, T]:
    start = perf_counter_ns()
    result = operation()
    return perf_counter_ns() - start, result


def peak(operation: Callable[[], object]) -> int:
    if tracemalloc.is_tracing():
        raise RuntimeError("Run with allocation tracing initially off")
    tracemalloc.start()
    try:
        operation()
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def check(condition: bool) -> None:
    if not condition:
        raise ValueError("Workload result differs from expected history")


def measure(case: str, mode: str) -> dict[str, int | float]:
    data = workload(case)
    logical = sum(map(len, data))
    if mode not in ("plain", "revision", "shared"):
        raise ValueError(mode)
    shared = mode == "shared"
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "source"
        files = root / "files"
        if mode == "plain":
            files.mkdir(parents=True)

            def write() -> None:
                for i, item in enumerate(data):
                    with (files / str(i)).open("xb") as stream:
                        check(stream.write(item) == len(item))
                        stream.flush()
                        os.fsync(stream.fileno())
                    if os.name == "posix":
                        fd = os.open(files, os.O_RDONLY)
                        try:
                            os.fsync(fd)
                        finally:
                            os.close(fd)

            def read() -> list[bytes]:
                return [(files / str(i)).read_bytes() for i in range(len(data))]
        else:
            repo = LocalRepository.create(root, deduplicate=shared)

            def write() -> None:
                for i, item in enumerate(data):
                    check(
                        repo.publish("a", "b", item, request=str(i), expected=i)
                        == i + 1
                    )

            def read() -> list[bytes]:
                doc = repo.load("a", "b")
                return [doc.read(i) for i in reversed(doc.history())]

        write_ns, _ = timed(write)
        read_ns, result = timed(read)
        check(result == data)
        payloads = list(files.iterdir())
        expected = set(data) if shared else data
        check(sorted(p.read_bytes() for p in payloads) == sorted(expected))
        stored = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
        metrics: dict[str, int | float] = dict(
            logical=logical,
            files=len(payloads),
            stored=stored,
            amplification=stored / logical,
            write_ns=write_ns,
            read_ns=read_ns,
            mib_s=logical * 1e9 / (1024**2 * read_ns),
            peak_bytes=peak(read),
        )
        if mode != "plain":

            def recover() -> list[bytes]:
                restored = shutil.copytree(root, Path(tmp) / "restore")
                doc = LocalRepository(restored).load("a", "b")
                return [doc.read(i) for i in reversed(doc.history())]

            latency, recovered = timed(recover)
            check(recovered == data)
            metrics["restore_ns"] = latency
        return metrics


def streaming() -> dict[str, int]:
    with TemporaryDirectory() as tmp:
        repo = LocalRepository.create(Path(tmp) / "stream", deduplicate=True)
        data = b"x" * (2**20)
        identity = ContentId(len(data), sha256(data).hexdigest())
        repo.publish("a", "b", data, request="1", expected=0)
        check(repo.load("a", "b").read(1) == data)
        return {
            "load_peak": peak(lambda: repo.load("a", "b")),
            "verify_peak": peak(lambda: repo.verify("a", identity)),
        }


def main() -> None:
    print(
        json.dumps(
            {
                "python": platform.python_version(),
                "sqlite": sqlite3.sqlite_version,
                "cases": CASES,
            }
        )
    )
    modes = ["plain", "revision", "shared"]
    for trial in range(3):
        for case in CASES:
            for mode in modes[trial:] + modes[:trial]:
                print(
                    json.dumps(
                        dict(trial=trial, case=case, mode=mode, **measure(case, mode))
                    )
                )
        print(json.dumps(dict(trial=trial, **streaming())))
    print(json.dumps({"verified": 27}))


if __name__ == "__main__":
    main()
