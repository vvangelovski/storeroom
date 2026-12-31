"""One surviving receiver, two stored uploads and two database timelines."""

from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import UUID

import django
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.db import connection, transaction
from django.utils import timezone

from storeroom.outbox import publication_key


def effects(messages: list[dict[str, object]], *, legacy: bool) -> list[object]:
    # The first payload also represents the record available for backfill.
    seen: set[tuple[object, ...]] = set()
    applied = []
    for msg in messages:
        identity: tuple[object, ...] = (
            ("site", msg["id"]) if legacy else publication_key("site", msg)
        )
        if identity not in seen:
            seen.add(identity)
            applied.append(msg["key"])
    return applied


def drill(root: Path) -> None:
    db = root / "outbox.sqlite"
    settings.configure(
        INSTALLED_APPS=["storeroom"],
        SECRET_KEY="fixture",
        USE_TZ=True,
        DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": db}},
        MEDIA_ROOT=root / "media",
        STOREROOM_OUTBOX=True,
    )
    django.setup()
    from storeroom import documents as d
    from storeroom import workers
    from storeroom.models import Event, Upload

    call_command("migrate", "storeroom", "0010", verbosity=0)
    for i, name in enumerate(("A", "B"), 1):
        content = name.encode()
        with patch.object(Upload._meta.pk, "get_default", return_value=UUID(int=i)):
            obj = d.reserve(
                tenant="shop",
                key=name,
                request="save",
                size=1,
                digest=sha256(content).hexdigest(),
                expected=0,
            )
        d.write("shop", obj.pk, ContentFile(content))
    connection.close()
    copyfile(db, root / "before")
    messages: list[dict[str, object]] = []

    def receive(payload: dict[str, object]) -> None:
        messages.append(payload)
        if len(messages) in (1, 3):
            raise TimeoutError("effect committed before reply loss")

    def publish(i: int) -> None:
        d.finalize("shop", UUID(int=i), authorize=lambda *_: True)

    def deliver() -> None:
        assert workers.dispatch("shop", receive, limit=1)["delivered"] == 1

    def retry() -> None:
        assert workers.dispatch("shop", receive, limit=1)["failed"] == 1
        Event.objects.filter(delivered=None).update(available=timezone.now())
        deliver()

    publish(1)
    retry()
    connection.close()
    copyfile(root / "before", db)
    call_command("migrate", "storeroom", "0011", verbosity=0)
    with transaction.atomic():
        publish(1)
        transaction.set_rollback(True)
    assert not Event.objects.exists()
    publish(2)
    retry()
    publish(1)
    publish(1)
    deliver()
    assert [m["id"] for m in messages] == [1, 1, 1, 1, 2]
    assert messages[0] == messages[1] and messages[2] == messages[3]
    assert messages[0]["token"] == messages[-1]["token"] != messages[2]["token"]
    assert effects(messages, legacy=True) == ["A", "A"]
    assert effects(messages, legacy=False) == ["A", "B"]
    assert effects(messages[2:], legacy=False) == ["B", "A"]  # no backfill repeats A
    assert workers.metrics("shop")["pending"] == 0
    connection.close()
    print(
        "IDs 1,1,1,1,2 | legacy effects A,A | backfilled stable effects A,B | empty cutover ledger repeats A"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as path:
        drill(Path(path))
