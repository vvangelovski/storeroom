import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Barrier
from unittest import skipUnless

from django.apps import apps
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage as storage
from django.db import connection, transaction
from django.test import TransactionTestCase

from storeroom import documents as d
from storeroom.models import Revision, Upload


def reserve(request="one", expected=0, data=b"signed"):
    return d.reserve(
        tenant="shop",
        key="agreement",
        request=request,
        expected=expected,
        digest=sha256(data).hexdigest(),
        size=len(data),
    )


def publish(row):
    return d.finalize("shop", row.pk, authorize=lambda doc, intent: True)


class Documents(TransactionTestCase):
    def test_replay(self):
        row = reserve()
        self.assertEqual(row.pk, reserve().pk)
        with self.assertRaises(d.Conflict):
            reserve(data=b"different")
        d.write("shop", row.pk, ContentFile(b"signed"))
        with self.assertRaises(PermissionError):
            d.finalize("shop", row.pk, authorize=lambda *args: False)
        with transaction.atomic():
            publish(row)
            transaction.set_rollback(True)
        self.assertFalse(Revision.objects.exists())
        self.assertEqual(publish(row), publish(row))
        data = b"x" * 2000000
        second = reserve("next", 1, data)
        d.write("shop", second.pk, ContentFile(data))
        publish(second)
        for n, expected in enumerate([b"signed", data], 1):
            with d.open_revision("shop", "agreement", n) as file:
                self.assertEqual(file.read(), expected)
        with self.assertRaises(Revision.DoesNotExist):
            d.open_revision("other", "agreement", 1)
        with self.assertRaises(Upload.DoesNotExist):
            d.cancel("other", row.pk)
        with self.assertRaises(d.Conflict):
            d.cancel("shop", row.pk)
        storage.delete(row.name)
        with self.assertRaises(d.Unverified):
            d.open_revision("shop", "agreement", 1)
        storage.save(row.name, ContentFile(b"forged"))
        with self.assertRaises(d.Unverified):
            d.open_revision("shop", "agreement", 1)

    def test_cancel(self):
        with transaction.atomic(), self.assertRaises(RuntimeError):
            reserve()
        row = reserve()
        d.write("shop", row.pk, ContentFile(b"wrong"))
        with self.assertRaises(d.Unverified):
            publish(row)
        d.cancel("shop", row.pk)
        with self.assertRaises(d.Conflict):
            publish(row)
        with self.assertRaises(d.Conflict):
            d.write("shop", row.pk, ContentFile(b"signed"))

    @skipUnless(apps.is_installed("attachments_framework"), "optional adapter")
    def test_import(self):
        from attachments_framework.models import Attachment

        a = Attachment(name="signed.pdf")
        a.file.name = a.generate_file_path()
        a.save()
        row = reserve()
        with self.assertRaises(ValueError):
            d.import_attachment("shop", row.pk, a)
        a.save_file(ContentFile(b"signed"), 6)
        a.mark_upload_completed()
        d.import_attachment("shop", row.pk, a)
        publish(row)
        self.assertNotEqual(row.name, a.file.name)

    @skipUnless(connection.vendor == "postgresql", "server")
    def test_race(self):
        first, other = reserve(), reserve("other")
        for row in (first, other):
            d.write("shop", row.pk, ContentFile(b"signed"))
        barrier = Barrier(3, timeout=15)

        def worker(row):
            try:
                barrier.wait()
                try:
                    return publish(row).pk
                except d.Conflict:
                    return None
            finally:
                connection.close()

        with ThreadPoolExecutor(3) as pool:
            result = list(pool.map(worker, [first, other, first]))
        self.assertEqual(result[0], result[2])
        self.assertEqual(set(result), {None, Revision.objects.get().pk})

    @skipUnless(connection.vendor == "postgresql", "server")
    def test_worker_exit(self):
        row = reserve()
        code = """
import os,django
from django.conf import settings
settings.DATABASES['default']['NAME']=os.environ['TEST_DATABASE']
settings.MEDIA_ROOT=os.environ['TEST_ROOT']
django.setup()
from storeroom.documents import write
from django.core.files.storage import default_storage
from django.core.files.base import ContentFile
save=default_storage.save
def crash(*args):
    save(*args)
    os._exit(73)
default_storage.save=crash
write('shop',os.environ['TOKEN'],ContentFile(b'signed'))
"""
        from django.conf import settings

        result = subprocess.run(
            [sys.executable, "-c", code],
            env=dict(
                os.environ,
                DJANGO_SETTINGS_MODULE="tests.settings",
                TEST_DATABASE=connection.settings_dict["NAME"],
                TEST_ROOT=settings.MEDIA_ROOT,
                TOKEN=str(row.pk),
            ),
            timeout=45,
        )
        self.assertEqual(result.returncode, 73)
        row.refresh_from_db()
        self.assertEqual(row.state, "writing")
        import json
        from io import StringIO

        from django.core.management import call_command

        args = dict(tenant="shop", token=str(row.pk))
        out = StringIO()
        call_command("storeroom", "reconcile", stdout=out, **args)
        self.assertEqual(json.loads(out.getvalue())["action"], "candidate")
        self.assertFalse(Revision.objects.exists())
        with self.settings(
            STOREROOM_AUTHORIZE_RECOVERY=lambda doc, upload: upload.pk == row.pk
        ):
            call_command(
                "storeroom", "reconcile", stdout=StringIO(), apply=True, **args
            )
        self.assertEqual(Revision.objects.count(), 1)
        self.assertEqual(publish(row), publish(row))
