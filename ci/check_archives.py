"""Compare package payloads from trusted local builds without extracting them."""

import sys
import tarfile
import zipfile
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check(wheel: Path, source: Path) -> None:
    expected = {
        p.relative_to(ROOT).as_posix(): p.read_bytes()
        for p in (ROOT / "storeroom").rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    }
    with zipfile.ZipFile(wheel) as z:
        names = z.namelist()
        if len(set(names)) != len(names) or z.testzip() is not None:
            raise ValueError("Invalid wheel")
        actual = {n: z.read(n) for n in names if ".dist-info/" not in n}
        if actual != expected:
            raise ValueError("Wheel payload mismatch")
    with tarfile.open(source, "r:gz") as archive:
        files: dict[str, bytes] = {}
        for item in archive:
            if item.isdir():
                continue
            root, sep, name = item.name.partition("/")
            if (
                not sep
                or root != source.name.removesuffix(".tar.gz")
                or not item.isfile()
                or name in files
                or ".." in name.split("/")
                or name.startswith("/")
            ):
                raise ValueError("Unexpected source member")
            stream = archive.extractfile(item)
            if stream is None:
                raise ValueError("Missing source member")
            files[name] = stream.read()
        if {k: v for k, v in files.items() if k.startswith("storeroom/")} != expected:
            raise ValueError("Source payload mismatch")
        for key in (
            "ci/qualify.py",
            "ci/check_archives.py",
            "tests/test_qualification.py",
            "docs/check-install.md",
            "docs/readiness.md",
            "pyproject.toml",
        ):
            if files.get(key) != (ROOT / key).read_bytes():
                raise ValueError(f"Missing or changed {key}")


if __name__ == "__main__":
    wheel, source = map(Path, sys.argv[1:])
    check(wheel, source)
    for artifact in (wheel, source):
        print(sha256(artifact.read_bytes()).hexdigest(), artifact.name)
