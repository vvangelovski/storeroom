"""Run from the repository root. Never import either implementation here."""

import shutil
import subprocess
import sys
import tomllib
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from packaging.requirements import Requirement

lab = Path(__file__).resolve().parent


def metadata(root: Path, stage: str) -> None:
    text = Path("pyproject.toml").read_text()
    if stage == "optional":
        text = text.replace(
            'dependencies=["Django>=5.2,<7"]', "dependencies=[]"
        ).replace(
            "[project.optional-dependencies]",
            '[project.optional-dependencies]\ndjango=["Django>=5.2,<7"]',
        )
        for key in ["s3", "azure", "gcs", "rest", "attachments"]:
            text = text.replace(key + "=[", key + '=["Django>=5.2,<7",')
    if stage == "staged":
        text = text.replace(
            "[project.optional-dependencies]",
            '[project.optional-dependencies]\ndjango=["Django>=5.2,<7"]',
        )
    target = root / "pyproject.toml"
    target.write_text(text)
    cfg = tomllib.loads(target.read_text())
    project = cfg["project"]
    assert project["name"] == "django-storeroom"
    assert cfg["tool"]["setuptools"]["packages"]["find"]["include"] == ["storeroom*"]
    groups = project["optional-dependencies"]
    original = tomllib.loads(Path("pyproject.toml").read_text())["project"][
        "optional-dependencies"
    ]
    for key, reqs0 in original.items():
        assert set(reqs0) <= set(groups[key])
    assert ("django" in groups) == (stage != "baseline")
    if stage == "optional":
        assert not project["dependencies"]
        # A naive move to [django] alone loses the direct bound on all old extras.
        assert all(
            not any(Requirement(req).name == "Django" for req in items)
            for items in original.values()
        )
    for key in ["", *groups]:
        reqs = [Requirement(x) for x in project["dependencies"] + groups.get(key, [])]
        includes = any(
            r.name == "Django" and "5.2.20" in r.specifier and "7" not in r.specifier
            for r in reqs
        )
        assert includes == (stage != "optional" or bool(key))
    print(stage, "direct requirement sets", list(groups), flush=True)


for mode in ("pure", "baseline", "staged"):
    with TemporaryDirectory() as name:
        root = Path(name)
        package = root / "storeroom"
        shutil.copytree(
            "storeroom", package, ignore=shutil.ignore_patterns("__pycache__")
        )
        if mode != "pure":
            shutil.copytree(
                "examples/contracts",
                root / "examples/contracts",
                ignore=shutil.ignore_patterns("__pycache__"),
            )
            (root / "examples/__init__.py").touch()
        if mode == "baseline":
            shutil.copyfile(lab / "core.py", root / "reference.py")
        else:
            core = package / "core"
            core.mkdir()
            shutil.copyfile(lab / "core.py", core / "__init__.py")
            (package / "outbox.py").rename(core / "outbox.py")
            (package / "outbox.py").write_text(
                "from .core.outbox import publication_key as publication_key\n"
            )
            # Replace only the original identifier loop in a private copy.
            f = package / "documents.py"
            text = f.read_text()
            start = text.index("    for value in (tenant, key, request, storage):")
            end = text.index("    if (\n        type(expected)", start)
            f.write_text(
                text[:start]
                + "    from .core import identifiers\n    identifiers(tenant,key,request,storage)\n"
                + text[end:]
            )
        metadata(root, "optional" if mode == "pure" else mode)
        subprocess.run(
            [
                sys.executable,
                "-I",
                *(["-S"] if mode == "pure" else []),
                str(lab / "check.py"),
                mode,
                name,
            ],
            cwd=root,
            check=True,
            timeout=18,
        )
        if mode == "baseline":
            baseline = (root / "contract").read_bytes()
        if mode == "staged":
            assert baseline == (root / "contract").read_bytes()
            print("schema and function signature match", sha256(baseline).hexdigest())
            tests = root / "tests"
            tests.mkdir()
            (tests / "__init__.py").touch()
            shutil.copyfile("tests/upgrade_0011.py", tests / "upgrade_0011.py")
            subprocess.run(
                [sys.executable, "-m", "tests.upgrade_0011"],
                cwd=root,
                check=True,
                timeout=18,
                env={"PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"},
            )
