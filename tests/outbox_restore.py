"""Offline rollback drill with one surviving in-memory receiver."""

from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import UUID

import django
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.db import OperationalError, connection, connections
from django.db.transaction import TransactionManagementError
from django.utils import timezone

from storeroom.outbox import publication_key


def drill(root):
    db = root / "ledger.sqlite"
    settings.configure(
        INSTALLED_APPS=["storeroom"],
        SECRET_KEY="fixture",
        USE_TZ=True,
        DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": db}},
        MEDIA_ROOT=root / "media",
        STOREROOM_OUTBOX=True,
    )
    django.setup()
    from storeroom import api, workers
    from storeroom.models import Event, Upload

    call_command("migrate", "storeroom", "0010", verbosity=0)
    connection.close()
    copyfile(db, root / "early")
    messages = []

    def receive(payload):
        messages.append(payload)
        if len(messages) == 1:
            raise TimeoutError

    for i in (1, 2):
        if i == 2:
            connection.close()
            copyfile(root / "early", db)
        with patch.object(Upload._meta.pk, "get_default", return_value=UUID(int=i)):
            api.publish(
                "a",
                "k",
                ContentFile(bytes([i])),
                request="one",
                expected=0,
                authorize=lambda *_: True,
            )
        if i == 1:
            assert workers.dispatch("a", receive, limit=1)["failed"] == 1
            Event.objects.update(available=timezone.now())

            def interrupt(run, sql, params, many, context):
                if (
                    'INSERT INTO "django_migrations"' in sql
                    and "0011_pending_copy" in params
                ):
                    raise OperationalError("interrupt after DDL")
                return run(sql, params, many, context)

            with connection.execute_wrapper(interrupt):
                try:
                    call_command("migrate", "storeroom", "0011", verbosity=0)
                except TransactionManagementError as error:
                    # SQLite checks constraints on schema editor exit, which
                    # can wrap the original fault on the broken connection.
                    assert isinstance(error.__cause__, OperationalError)
                    assert str(error.__cause__) == "interrupt after DDL"
                except OperationalError as error:
                    assert str(error) == "interrupt after DDL"
                else:
                    raise AssertionError("missed migration fault")
            connection.close()
            del connections["default"]
            assert "storeroom_pendingcopy" not in connection.introspection.table_names()
            assert Event.objects.get().attempts == 1
            print(
                "0011 marker interruption: schema rolled back, pending attempt preserved"
            )
        call_command("migrate", "storeroom", "0011", verbosity=0)
        assert "storeroom_pendingcopy" in connection.introspection.table_names()
        assert workers.dispatch("a", receive, limit=1)["delivered"] == 1
    connection.close()
    assert messages[0] == messages[1] and messages[1]["token"] != messages[2]["token"]
    assert len({("deployment", m["id"]) for m in messages}) == 1
    print(
        "legacy IDs",
        [m["id"] for m in messages],
        "distinct tokens",
        len({m["token"] for m in messages}),
    )
    assert workers.publication_key is publication_key
    keys = [publication_key("deployment", m) for m in messages]
    for field in ("token", "type", "tenant"):
        try:
            publication_key("deployment", {**messages[0], field: ""})
        except ValueError:
            continue
        raise AssertionError("accepted invalid identity")
    assert keys[0] == keys[1] != keys[2]
    assert workers.publication_key("other", messages[0]) != keys[0]
    assert (
        workers.publication_key("deployment", dict(messages[0], tenant="b")) != keys[0]
    )
    print("new keys: two publications, one duplicate")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        drill(Path(tmp))
