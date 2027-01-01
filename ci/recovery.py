"""Disposable Linux recovery exercise. No user-supplied paths."""

import json
import os
import resource
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID, uuid4

import django
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.core.management import call_command
from django.db import OperationalError, connection
from django.utils import timezone

from .check_snapshot import verify

notes = [f"Freezer A, reading {i}, {-20 + i % 3} C\n".encode() for i in range(1, 13)]
check = TestCase()


def setup(root):
    settings.configure(
        INSTALLED_APPS=["storeroom"],
        USE_TZ=True,
        SECRET_KEY="fixture",
        DATABASES={
            "default": {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": root / "db",
                "OPTIONS": {"timeout": 2},
            }
        },
        MEDIA_ROOT=root / "media",
        STOREROOM_OUTBOX=True,
    )
    django.setup()


def publish(i):
    from storeroom.api import publish as append

    return append(
        "lab",
        "log",
        ContentFile(notes[i - 1]),
        request=str(i),
        expected=i - 1,
        authorize=lambda *_: True,
    )


def crash(root):
    setup(root)
    call_command("migrate", verbosity=0)
    save = FileSystemStorage.save

    def cut(storage, *args, **kwargs):
        name = save(storage, *args, **kwargs)
        path = Path(storage.path(name))
        with path.open("rb") as stream:
            os.fsync(stream.fileno())
        for directory in (path.parent, path.parent.parent, root):
            fd = os.open(directory, os.O_DIRECTORY)
            os.fsync(fd)
            os.close(fd)
        os._exit(73)

    with patch.object(FileSystemStorage, "save", cut):
        publish(1)


def race(root):
    from storeroom import documents
    from storeroom.models import Revision, Upload

    row = Upload.objects.get()
    check.assertEqual(row.state, "writing")
    check.assertEqual((root / "media" / row.name).read_bytes(), notes[0])
    check.assertFalse(Revision.objects.exists())
    barrier = Barrier(2, timeout=5)

    def retry():
        try:
            barrier.wait()
            for attempt in range(3):
                try:
                    return documents.finalize(
                        "lab", row.pk, authorize=lambda *_: True
                    ).pk
                except OperationalError as error:
                    if "locked" not in str(error) or attempt == 2:
                        raise
                    time.sleep(0.05)
        finally:
            connection.close()

    with ThreadPoolExecutor(2) as pool:
        results = [pool.submit(retry) for _ in range(2)]
        check.assertEqual(
            [r.result(timeout=10) for r in results], [Revision.objects.get().pk] * 2
        )
    print("writing after exit 73, two retries, one revision")


def sample(i, start, cpu):
    elapsed = time.monotonic() - start
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    fds = len(os.listdir("/proc/self/fd"))
    print(
        i,
        "elapsed",
        round(elapsed, 4),
        "cpu",
        round(time.process_time() - cpu, 4),
        "peak_KiB",
        rss,
        "fds",
        fds,
    )
    check.assertLessEqual(rss, 262144)
    check.assertLessEqual(fds, 32)
    check.assertLessEqual(elapsed, 15)
    return elapsed


def live(root):
    source = root / "source"
    setup(source)
    from storeroom import lifecycle, protection, workers
    from storeroom.models import Event

    start, cpu = time.monotonic(), time.process_time()
    sample(0, start, cpu)
    race(source)
    for i in range(2, 13):
        time.sleep(0.1)
        check.assertEqual(publish(i).number, i)
        if i % 4 == 0:
            elapsed = sample(i, start, cpu)
    check.assertGreaterEqual(elapsed, 1)
    connection.close()
    ids = verify(source, "lab", notes)
    until = timezone.now() + timedelta(days=7)
    lifecycle.retain("lab", ids[0], until)
    connection.close()
    shutil.copytree(source, root / "backup")
    lifecycle.hold("lab", ids[1], "review", "staff")
    evidence = protection.export_holds("lab")
    (root / "evidence").write_bytes(evidence)
    effects = set()

    def receive(payload):
        effects.add(workers.publication_key("local", payload))

    successor = uuid4()

    def delayed(payload):
        receive(payload)
        # Inject a replacement lease before its owner acknowledges.
        Event.objects.filter(pk=payload["id"]).update(
            lease=successor, available=timezone.now() + timedelta(minutes=5)
        )

    check.assertEqual(workers.dispatch("lab", delayed, limit=1)["lost"], 1)
    pending = Event.objects.get(lease=successor)
    check.assertIsNone(pending.delivered)
    Event.objects.filter(pk=pending.pk).update(available=timezone.now())
    check.assertEqual(workers.dispatch("lab", receive)["delivered"], 12)
    pending.refresh_from_db()
    check.assertEqual(pending.attempts, 2)
    check.assertIsNotNone(pending.delivered)
    check.assertEqual(
        effects, {("local", "lab", "revision.published", str(UUID(x))) for x in ids}
    )
    (root / "oracle").write_text(
        json.dumps(
            [ids, until.isoformat(), sha256(evidence).hexdigest(), sorted(effects)]
        )
    )
    connection.close()
    print("stale worker fenced, 12 receiver identities")


def restore(root):
    ids, until, pin, receipts = json.loads((root / "oracle").read_text())
    backup = root / "backup"
    bad = root / "bad"
    shutil.copytree(backup, bad)
    path = bad / "media" / "storeroom" / ids[0]
    for data in (b"x" * len(notes[0]), notes[0][:-1]):
        path.write_bytes(data)
        with check.assertRaisesRegex(ValueError, "wrong content"):
            verify(bad, "lab", notes)
    with check.assertRaisesRegex(ValueError, "wrong scope"):
        verify(backup, "other", notes)
    print("refused corruption, truncation and wrong tenant")
    start = time.monotonic()
    target = root / "restored"
    shutil.copytree(backup, target)
    check.assertEqual(verify(target, "lab", notes), ids)
    setup(target)
    from storeroom import documents, lifecycle, protection, workers
    from storeroom.models import Event, Upload

    settings.STOREROOM_RECOVERY_INCIDENT = "local"
    settings.STOREROOM_HOLD_DIGESTS = {"lab": pin}
    with check.assertRaisesRegex(documents.Conflict, "Reconcile"):
        workers.dispatch("lab", lambda _: None)
    evidence = (root / "evidence").read_bytes()
    check.assertEqual(Upload.objects.get(pk=ids[0]).retain_until.isoformat(), until)
    for apply in (False, True):
        check.assertEqual(protection.reconcile_holds("lab", evidence, apply=apply), 1)
    for token in ids[:2]:
        with check.assertRaisesRegex(documents.Conflict, "Protected"):
            lifecycle.withdraw("lab", token, "staff", apply=True)
    effects = set(map(tuple, receipts))
    seen = set()

    def replay(payload):
        identity = workers.publication_key("local", payload)
        seen.add(identity)
        effects.add(identity)

    check.assertEqual(workers.dispatch("lab", replay)["delivered"], 12)
    check.assertEqual(seen, set(map(tuple, receipts)))
    check.assertEqual(len(effects), 12)
    connection.close()
    check.assertEqual(protection.export_holds("lab"), evidence)
    check.assertFalse(Event.objects.filter(delivered=None).exists())
    connection.close()
    check.assertEqual(verify(target, "lab", notes), ids)
    elapsed = time.monotonic() - start
    check.assertLess(elapsed, 10)
    print(
        "recovery_seconds",
        round(elapsed, 4),
        "missing 0, repaired holds 1, pending 0, extra simulated effects 0",
    )


def run():
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        (root / "source").mkdir()
        for phase, path, code in ((crash, root / "source", 73), (live, root, 0)):
            child = get_context("spawn").Process(target=phase, args=(path,))
            child.start()
            child.join(20)
            if child.is_alive():
                child.kill()
                child.join()
                raise TimeoutError(phase.__name__)
            check.assertEqual(child.exitcode, code)
        restore(root)


if __name__ == "__main__":
    run()
