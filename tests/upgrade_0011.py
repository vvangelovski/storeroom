"""Fresh-process upgrade rehearsal using only disposable SQLite and local files."""

import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch
from uuid import UUID

import django
from django.conf import settings
from django.core.management import call_command
from django.db import OperationalError, connection, transaction
from django.db.migrations.exceptions import IrreversibleError
from django.db.migrations.executor import MigrationExecutor

A = UUID(int=1)
B = UUID(int=2)
KEY = ("shop", A)
BODY = b"abc"
SOURCE = "storeroom/" + A.hex
RETURNED = "storeroom/" + B.hex + "_alt"
OLD = "0010_restore_source"
NEW = "0011_pending_copy"


def migrate(target: str) -> None:
    call_command("migrate", "storeroom", target, verbosity=0)


@contextmanager
def refused(error: type[Exception]) -> Iterator[None]:
    try:
        yield
    except error:
        return
    raise AssertionError(f"expected {error.__name__}")


def seed(root: Path) -> None:
    migrate(OLD)
    apps = MigrationExecutor(connection).loader.project_state([("storeroom", OLD)]).apps

    def rows(name: str) -> Any:
        return apps.get_model("storeroom", name).objects

    doc = rows("Document").create(tenant="shop", key="memo", head=1)
    common = dict(
        document=doc, storage="default", size=3, digest=sha256(BODY).hexdigest()
    )
    source = rows("Upload").create(
        **common, id=A, request="one", expected=0, name=SOURCE, state="published"
    )
    rev = rows("Revision").create(document=doc, number=1, upload=source)
    rows("Event").create(revision=rev, available=datetime(2020, 1, 1, tzinfo=UTC))
    rows("Part").create(upload=source, number=0, data=BODY, digest=source.digest)
    rows("Hold").create(upload=source, reference="legal", actor="clerk")
    rows("Upload").create(
        **common,
        id=B,
        request="restore",
        expected=1,
        restore_source=A,
        name="storeroom/" + B.hex,
        pending_name=RETURNED,
        state="writing",
    )
    (root / "default" / "storeroom").mkdir(parents=True)
    (root / "default" / RETURNED).write_bytes(BODY)
    # The source object is absent. Only its SQL part is attributed to it.
    print("0010: held publication, SQL part, queued event, interrupted restore")


def check_held() -> None:
    from storeroom import documents as d
    from storeroom import lifecycle as life

    with refused(d.Conflict):
        life.withdraw(*KEY, "staff", apply=True)


def legacy_retry() -> None:
    from storeroom import documents as d

    intent = dict(
        tenant="shop",
        key="memo",
        request="one",
        expected=0,
        size=3,
        digest=sha256(BODY).hexdigest(),
    )
    assert d.reserve(**intent).pk == A
    with refused(d.Conflict):
        d.reserve(**intent, author="other")


def upgrade(root: Path) -> None:
    from storeroom import documents as d
    from storeroom import maintenance as ops
    from storeroom.models import Event, Part, Upload

    for target in (OLD, NEW, NEW, OLD, NEW):
        migrate(target)
        assert ("storeroom_pendingcopy" in connection.introspection.table_names()) == (
            target == NEW
        )
        if target == NEW:
            with connection.cursor() as cursor:
                indexes = connection.introspection.get_constraints(
                    cursor, "storeroom_pendingcopy"
                )
            assert indexes["storeroom_copy_by_upload"]["columns"] == ["upload_id", "id"]
        check_held()
        legacy_retry()
        for apply in (False, True):
            with refused(d.MissingObject):
                ops.collect(*KEY, age=timedelta(), apply=apply)
        assert Part.objects.get().data == BODY
        assert Event.objects.get().attempts == 0
        assert Upload.objects.get(pk=A).restore_source is None
        assert Upload.objects.get(pk=B).pending_name == RETURNED
    assert not ops.pending_copies(*KEY).exists()
    # Synthetic independent backup verified against the reservation.
    (root / "default" / SOURCE).write_bytes(BODY)
    assert d.read_bytes("shop", "memo", 1) == BODY
    assert ops.collect(*KEY, age=timedelta()) == 1
    with transaction.atomic():
        assert ops.recover_locator("shop", B, apply=True)
        transaction.set_rollback(True)
    assert ops.recover_locator("shop", B)
    print(
        "upgrade, no-op, empty reversal and re-upgrade preserved hold, part, event and pending name"
    )


def restore() -> Any:
    from storeroom import api
    from storeroom.models import Revision

    return api.restore(
        Revision.objects.get(number=1),
        expected=1,
        request="restore",
        authorize=lambda *_: True,
    )


def interrupt(root: Path) -> None:
    from django.core.files.storage import storages

    from storeroom import api
    from storeroom import documents as d
    from storeroom import lifecycle as life
    from storeroom import maintenance as ops
    from storeroom.models import Event, Revision

    source = Revision.objects.get(number=1)
    with refused(d.Conflict):
        api.restore(source, expected=0, request="one", authorize=lambda *_: True)
    with refused(d.Conflict):
        restore()
    assert ops.recover_locator("shop", B, apply=True)
    assert not ops.recover_locator("shop", B, apply=True)
    commit = connection.commit

    def lost() -> None:
        commit()
        if Event.objects.count() == 2:
            raise OperationalError("lost reply")

    with patch.object(connection, "commit", lost), refused(OperationalError):
        restore()
    assert Revision.objects.count() == 2
    disk = storages["backup"]
    (root / "backup" / "storeroom").mkdir(parents=True)

    def cut(
        run: Callable[..., Any], sql: str, params: Any, many: bool, context: Any
    ) -> Any:
        if 'INSERT INTO "storeroom_replica"' in sql:
            raise OperationalError("insert cut")
        return run(sql, params, many, context)

    for n in (3, 4, 5):
        identifier = UUID(int=n)
        (root / "backup" / "storeroom" / identifier.hex).write_bytes(b"old")
        with (
            patch.object(life, "uuid4", return_value=identifier),
            patch.object(
                disk, "get_alternative_name", lambda stem, ext: stem + "_alt" + ext
            ),
        ):
            if n == 5:
                replica = life.replicate(*KEY, "backup")
                life.promote(*KEY, replica.pk, apply=True)
            else:
                with connection.execute_wrapper(cut), refused(OperationalError):
                    life.replicate(*KEY, "backup")
        assert (root / "backup" / "storeroom" / identifier.hex).read_bytes() == b"old"
    print(
        "restore committed without reply; two interrupted renames and one promoted retry"
    )


def reopen(root: Path) -> None:
    from storeroom import documents as d
    from storeroom import maintenance as ops
    from storeroom.models import Event, Revision, Upload

    check_held()
    legacy_retry()
    assert restore().upload_id == restore().upload_id == B
    assert Revision.objects.count() == Event.objects.count() == 2
    assert Upload.objects.get(pk=B).name == RETURNED
    assert d.read_bytes("shop", "memo", 2) == BODY
    assert Upload.objects.get(pk=A).initial_storage == "default"
    assert list(ops.pending_copies(*KEY)) == [
        ("backup", "storeroom/" + UUID(int=n).hex + "_alt") for n in (3, 4)
    ]
    with refused(Upload.DoesNotExist):
        ops.pending_copies("other", A)
    for alias, name in ops.pending_copies(*KEY):
        assert (root / alias / name).read_bytes() == BODY
    assert ops.collect(*KEY, age=timedelta(), apply=True) == 1
    assert ops.collect(*KEY, age=timedelta(), apply=True) == 0
    check_held()
    print(
        "reopened: exact restore replay, two private receipts, verified cleanup and intact hold"
    )


def downgrade(root: Path) -> None:
    from storeroom.models import PendingCopy

    assert PendingCopy.objects.count() == 2
    with refused(IrreversibleError):
        migrate(OLD)
    connection.close()
    assert PendingCopy.objects.count() == 2
    assert ("storeroom", NEW) in MigrationExecutor(connection).loader.applied_migrations
    check_held()
    print("occupied rollback refused without receipt loss")


STEPS = (seed, upgrade, interrupt, reopen, downgrade)
if __name__ == "__main__":
    if len(sys.argv) == 1:
        with TemporaryDirectory() as tmp:
            for step in STEPS:
                subprocess.run(
                    [sys.executable, "-m", "tests.upgrade_0011", tmp, step.__name__],
                    check=True,
                )
    else:
        folder = Path(sys.argv[1])
        settings.configure(
            INSTALLED_APPS=["storeroom"],
            SECRET_KEY="fixture",
            USE_TZ=True,
            DATABASES={
                "default": {
                    "ENGINE": "django.db.backends.sqlite3",
                    "NAME": folder / "test.db",
                }
            },
            STORAGES={
                a: {
                    "BACKEND": "django.core.files.storage.FileSystemStorage",
                    "OPTIONS": {"location": str(folder / a)},
                }
                for a in ("default", "backup")
            },
            STOREROOM_OUTBOX=True,
        )
        django.setup()
        next(step for step in STEPS if step.__name__ == sys.argv[2])(folder)
        connection.close()
