"""Reproduce the mean of a frozen set of cold-room readings."""

import argparse
import json
import shutil
from hashlib import sha256
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from storeroom.core import Unverified
from storeroom.core.repository import LocalRepository

from .private_lab import check_directory

INPUT = b"minute,celsius\n0,3\n5,5\n10,4\n"


def artifacts(data):
    result = f"mean={mean(int(line.split(',')[1]) for line in data.decode().splitlines()[1:])} C".encode()
    record = {
        "run": "cold17",
        "method": "arithmetic-mean-v1",
        "input": ["probe.csv", 1, sha256(data).hexdigest()],
        "output": ["summary", 1, sha256(result).hexdigest()],
    }
    return {
        "probe.csv": data,
        "summary": result,
        "run": json.dumps(record, sort_keys=True).encode(),
    }


def replay(path):
    store = LocalRepository(path)
    data = store.load("lab", "probe.csv").read(1)
    if data != INPUT:
        raise Unverified("Unexpected probe")
    for key, value in artifacts(data).items():
        doc = store.load("lab", key)
        if list(doc.history()) != [1] or doc.read(1) != value:
            raise Unverified("Run mismatch")


def verified_copy(source, target):
    replay(source)
    if target.exists():
        replay(target)
        return
    with TemporaryDirectory(dir=target.parent) as work:
        stage = shutil.copytree(source, Path(work) / "stage")
        replay(stage)
        stage.rename(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("action", choices=["record", "damage", "restore", "replay"])
    args = parser.parse_args()
    base = args.directory
    check_directory(base, "cold17", "backup", "restored", "damaged")
    source, backup, target = (base / name for name in ("cold17", "backup", "restored"))
    if args.action == "record":
        if not source.exists():
            with TemporaryDirectory(dir=base) as work:
                stage = Path(work) / "stage"
                store = LocalRepository.create(stage)
                for key, value in artifacts(INPUT).items():
                    store.publish("lab", key, value, request="cold17", expected=0)
                replay(stage)
                stage.rename(source)
        verified_copy(source, backup)
        print("cold17 recorded and backed up")
    elif args.action == "damage":
        replay(source)
        damaged = shutil.copytree(source, base / "damaged")
        for file in (damaged / "files").iterdir():
            if file.read_bytes() == INPUT:
                file.write_bytes(INPUT.replace(b"5,5", b"5,9"))
        try:
            replay(damaged)
        except Unverified:
            print("damaged probe refused")
            return
        raise RuntimeError("Damage went undetected")
    elif args.action == "restore":
        verified_copy(backup, target)
        print("verified restore")
    else:
        replay(target)
        print("cold17 mean=4 C | provenance matched")


if __name__ == "__main__":
    main()
