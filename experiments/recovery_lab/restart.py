"""Run four independent phases, closing each interpreter before the next."""

import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import UUID

from django.core.management import call_command
from django.db import OperationalError, connection
from django.db.migrations.executor import MigrationExecutor

from .lab import cut_commit, setup

DATA = b"abc"
TOKEN = UUID(int=1)
NAME = "storeroom/" + TOKEN.hex
KEY = ("a", TOKEN)


def old_schema():
    call_command("migrate", "storeroom", "0005", verbosity=0)
    executor = MigrationExecutor(connection)
    target = executor.loader.get_migration_by_prefix("storeroom", "0005")
    apps = executor.loader.project_state([("storeroom", target.name)]).apps
    doc = apps.get_model("storeroom", "Document").objects.create(tenant="a", key="k")
    digest = sha256(DATA).hexdigest()
    row = apps.get_model("storeroom", "Upload").objects.create(
        document=doc,
        id=TOKEN,
        request="one",
        expected=0,
        storage="default",
        name=NAME,
        state="staging",
        size=3,
        digest=digest,
    )
    apps.get_model("storeroom", "Part").objects.create(
        upload=row, number=0, data=DATA, digest=digest
    )

    def stop(run, sql, params, many, context):
        if sql.startswith("CREATE TABLE") and '"stage"' in sql:
            assert '"locator"' in sql
            raise OperationalError("second field")
        return run(sql, params, many, context)

    try:
        with connection.execute_wrapper(stop):
            call_command("migrate", "storeroom", "0006", verbosity=0)
    except OperationalError as error:
        assert str(error) == "second field"
    else:
        raise AssertionError("missed schema cut")
    print("0006 interrupted during second field")


def cut_move(root):
    from storeroom import documents as d
    from storeroom import lifecycle as life
    from storeroom import moves, multipart
    from storeroom.models import Part

    with connection.cursor() as cursor:
        columns = {
            c.name
            for c in connection.introspection.get_table_description(
                cursor, "storeroom_part"
            )
        }
        assert not columns.intersection({"locator", "stage"})
        cursor.execute("SELECT data FROM storeroom_part")
        assert cursor.fetchall() == [(DATA,)]
    call_command("migrate", verbosity=0)
    assert Part.objects.get().stage == Part.objects.get().locator == ""

    def allow(doc, row):
        return doc.tenant == "a" and row.pk == TOKEN

    multipart.assemble(*KEY, authorize=allow)
    d.finalize(*KEY, authorize=allow)
    connection.close()
    copyfile(root / "lab.db", root / "early.db")
    life.hold(*KEY, "case", "staff")
    step = moves.prepare(*KEY, "move", "backup")
    try:
        with patch.object(life, "uuid4", return_value=UUID(int=2)), cut_commit():
            moves.advance("a", step.pk)
    except OperationalError as error:
        assert str(error) == "commit"
    else:
        raise AssertionError("missed cutover")
    print("0005 intact, upgrade and publication succeeded, cutover commit interrupted")


def resume(root):
    from storeroom import documents as d
    from storeroom import lifecycle as life
    from storeroom import moves
    from storeroom.models import Move, Replica, Upload

    step = Move.objects.get()
    assert step.state == "copied" and Upload.objects.get().storage == "default"
    assert moves.advance("a", step.pk, inspect=True) == "copied"
    for _ in range(2):
        assert moves.advance("a", step.pk) == "moved"
    assert Replica.objects.count() == 2 and Upload.objects.get().storage == "backup"
    assert len(list((root / "backup" / "storeroom").iterdir())) == 1
    assert d.read_bytes("a", "k", 1) == DATA
    try:
        life.withdraw(*KEY, "staff", apply=True)
    except d.Conflict:
        pass
    else:
        raise AssertionError("hold ignored")
    assert moves.advance("a", step.pk, rollback=True) == "reverted"
    assert Upload.objects.get().name == NAME and d.read_bytes("a", "k", 1) == DATA
    connection.close()
    copyfile(root / "early.db", root / "lab.db")
    print(
        "copied -> moved twice -> reverted, hold blocked withdrawal, restored early SQL"
    )


def skew():
    from storeroom import documents as d
    from storeroom import lifecycle as life
    from storeroom import maintenance as ops
    from storeroom.models import Hold, Revision

    assert not Hold.objects.exists()
    assert ops.audit(*KEY) == {"primary": "verified", "replicas": []}
    assert list(ops.untracked("backup")) == ["storeroom/" + UUID(int=2).hex]
    life.withdraw(*KEY, "staff", apply=True)
    try:
        d.read_bytes("a", "k", 1)
    except Revision.DoesNotExist:
        print(
            "older SQL: verified audit, later replica untracked, later hold absent, withdrawal allowed"
        )
    else:
        raise AssertionError("withdrawal ineffective")


if __name__ == "__main__":
    phases = ["schema", "move", "resume", "skew"]
    if len(sys.argv) == 1:
        with TemporaryDirectory() as directory:
            for phase in phases:
                subprocess.run(
                    [sys.executable, "-m", __spec__.name, phase, directory], check=True
                )
    else:
        root = Path(sys.argv[2])
        setup(root)
        phase = sys.argv[1]
        if phase == "schema":
            old_schema()
        elif phase == "move":
            cut_move(root)
        elif phase == "resume":
            resume(root)
        elif phase == "skew":
            skew()
        connection.close()
