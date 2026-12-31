"""Explicit offline drill. Each phase runs in a fresh interpreter on tiny fake data."""

import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import UUID

import django
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.db import OperationalError, connection
from django.db.migrations.executor import MigrationExecutor

KEY = ("shop", UUID(int=1))
DATA = b"abc"
NAME = "storeroom/" + KEY[1].hex


def prepare(root):
    from storeroom import lifecycle as life
    from storeroom import protection
    from storeroom.models import Upload

    call_command("migrate", "storeroom", "0007", verbosity=0)
    old = (
        MigrationExecutor(connection)
        .loader.project_state([("storeroom", "0007_move")])
        .apps
    )
    doc = old.get_model("storeroom", "Document").objects.create(
        tenant="shop", key="file", head=1
    )
    upload = old.get_model("storeroom", "Upload").objects.create(
        document=doc,
        id=KEY[1],
        request="one",
        expected=0,
        storage="default",
        name=NAME,
        state="published",
        size=len(DATA),
        digest=sha256(DATA).hexdigest(),
    )
    old.get_model("storeroom", "Revision").objects.create(
        document=doc, number=1, upload=upload
    )
    default_storage.save(NAME, ContentFile(DATA))
    call_command("migrate", verbosity=0)
    row = Upload.objects.get()
    assert row.restore_source is None and row.pending_name == ""
    connection.close()
    copyfile(root / "db", root / "early")
    life.hold(*KEY, "legal", "staff")
    evidence = protection.export_holds("shop")
    (root / "evidence").write_bytes(evidence)
    (root / "pin").write_text(sha256(evidence).hexdigest())
    connection.close()
    copyfile(root / "early", root / "db")
    print("0007 upgraded and earlier SQL restored with independent evidence retained")


def recover(root):
    from storeroom import api, protection
    from storeroom import documents as d
    from storeroom import lifecycle as life
    from storeroom import maintenance as ops
    from storeroom.models import Revision

    assert ops.audit(*KEY)["primary"] == "verified"
    try:
        life.withdraw(*KEY, "staff", apply=True)
    except d.Conflict as exc:
        assert "Reconcile" in str(exc)
    else:
        raise AssertionError("restored database opened early")
    evidence = (root / "evidence").read_bytes()
    assert protection.reconcile_holds("shop", evidence) == 1
    assert protection.reconcile_holds("shop", evidence, apply=True) == 1

    def interrupt(run, sql, params, many, context):
        if 'SET "name"' in sql:
            raise OperationalError("locator cut")
        return run(sql, params, many, context)

    save = default_storage.save
    with (
        patch.object(
            default_storage, "save", lambda name, data: save(name + "_alternate", data)
        ),
        connection.execute_wrapper(interrupt),
    ):
        try:
            api.restore(
                Revision.objects.get(),
                expected=1,
                request="again",
                authorize=lambda *_: True,
            )
        except OperationalError as error:
            assert str(error) == "locator cut"
        else:
            raise AssertionError("missed cut")
    print(
        "withdrawal blocked, active hold reinstated, alternate name update interrupted"
    )


def replay():
    from storeroom import api
    from storeroom import documents as d
    from storeroom import lifecycle as life
    from storeroom import maintenance as ops
    from storeroom.models import Revision, Upload

    try:
        life.withdraw(*KEY, "staff", apply=True)
    except d.Conflict as exc:
        assert "Protected" in str(exc)
    else:
        raise AssertionError("hold lost")
    target = Upload.objects.get(request="again")
    assert target.pending_name.endswith("_alternate")
    assert ops.recover_locator("shop", target.pk, apply=True)

    def restore():
        return api.restore(
            Revision.objects.get(number=1),
            expected=1,
            request="again",
            authorize=lambda *_: True,
        )

    commit = connection.commit

    def lose():
        commit()
        if Revision.objects.filter(number=2).exists():
            raise OperationalError("lost reply")

    try:
        with patch.object(connection, "commit", lose):
            restore()
    except OperationalError as error:
        assert str(error) == "lost reply"
    else:
        raise AssertionError("missed commit")
    replica = life.replicate(*KEY, "backup")
    life.promote(*KEY, replica.pk, apply=True)
    print(
        "hold persisted, locator recovered, append committed without reply, source promoted"
    )


def confirm():
    from storeroom import api
    from storeroom import documents as d
    from storeroom.models import Revision

    result = api.restore(
        Revision.objects.get(number=1),
        expected=1,
        request="again",
        authorize=lambda *_: True,
    )
    assert result.number == 2 and Revision.objects.count() == 2
    assert result.upload.name.endswith("_alternate")
    assert d.read_bytes("shop", "file", 2) == DATA
    print("same request confirmed revision 2 across restart")


def phase(root, action):
    settings.configure(
        INSTALLED_APPS=["storeroom"],
        USE_TZ=True,
        SECRET_KEY="fixture",
        DATABASES={
            "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": root / "db"}
        },
        STORAGES={
            a: {
                "BACKEND": "django.core.files.storage.FileSystemStorage",
                "OPTIONS": {"location": str(root / a)},
            }
            for a in ("default", "backup")
        },
    )
    if action != "prepare":
        settings.STOREROOM_RECOVERY_INCIDENT = "fixture-restore"
        settings.STOREROOM_HOLD_DIGESTS = {"shop": (root / "pin").read_text()}
    django.setup()
    if action == "prepare":
        prepare(root)
    elif action == "recover":
        recover(root)
    elif action == "replay":
        replay()
    else:
        confirm()
    connection.close()


if __name__ == "__main__":
    if len(sys.argv) == 1:
        with TemporaryDirectory() as path:
            for action in ("prepare", "recover", "replay", "confirm"):
                subprocess.run(
                    [sys.executable, "-m", "tests.recovery_restart", path, action],
                    check=True,
                )
    else:
        phase(Path(sys.argv[1]), sys.argv[2])
