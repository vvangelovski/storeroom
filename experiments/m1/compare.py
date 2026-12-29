"""Disposable M1 comparison. Run one interpreter per storage backend."""

import os, sys, time, tempfile
from hashlib import sha256
from uuid import uuid4
import django
from django.conf import settings

root = tempfile.TemporaryDirectory()
backend = sys.argv[1]
config = {
    "BACKEND": "django.core.files.storage.FileSystemStorage",
    "OPTIONS": {"location": root.name},
}
if backend == "s3":
    config = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": dict(
            bucket_name="storeroom-trial",
            endpoint_url="http://127.0.0.1:" + os.environ["PORT"],
            access_key=os.environ["RUSTFS_ACCESS_KEY"],
            secret_key=os.environ["RUSTFS_SECRET_KEY"],
            region_name="us-east-1",
            addressing_style="path",
            signature_version="s3v4",
        ),
    }
settings.configure(
    SECRET_KEY="disposable",
    INSTALLED_APPS=[
        "django.contrib.auth",
        "django.contrib.contenttypes",
        "attachments_framework",
    ],
    DATABASES={"default": dict(ENGINE="django.db.backends.sqlite3", NAME=":memory:")},
    STORAGES={"default": config},
)
django.setup()
from django.core.files.storage import default_storage as storage
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.db import connection, models, transaction
from attachments_framework.models import Attachment

if backend == "s3":
    from botocore.exceptions import EndpointConnectionError

    client = storage.connection.meta.client
    for i in range(40):
        try:
            client.list_buckets()
            break
        except EndpointConnectionError:
            time.sleep(0.5)
    client.create_bucket(Bucket=storage.bucket_name)
    client.put_bucket_versioning(
        Bucket=storage.bucket_name, VersioningConfiguration=dict(Status="Enabled")
    )

call_command("migrate", verbosity=0, interactive=False)


class Revision(models.Model):
    strategy = models.TextField()
    tenant = models.TextField(default="north")
    document = models.TextField(default="agreement")
    number = models.IntegerField()
    file = models.FileField()
    attachment = models.ForeignKey(Attachment, null=True, on_delete=models.PROTECT)
    digest = models.TextField(default="")
    ready = models.BooleanField(default=True)

    class Meta:
        app_label = "trial"
        unique_together = (("strategy", "tenant", "document", "number"),)


with connection.schema_editor() as editor:
    editor.create_model(Revision)


def digest(data):
    return sha256(data).hexdigest()


def recover(row):
    if not storage.exists(row.file.name):
        return "missing"
    with row.file.open("rb") as f:
        if digest(f.read()) != row.digest:
            return "mismatch"
    if not row.ready:
        if row.attachment_id and not row.attachment.is_upload_completed:
            row.attachment.mark_upload_completed()
        row.ready = True
        row.save(update_fields=["ready"])
    return "verified"


class Interrupted(Exception):
    pass


def upload(strategy, n, data, fail=False):
    row = Revision(strategy=strategy, number=n)
    key = uuid4().hex
    if strategy.startswith("framework"):
        a = Attachment(name="agreement.pdf")
        a.file.name = a.generate_file_path()
        a.save()
    if strategy.endswith("staged"):
        if strategy.startswith("framework"):
            row.attachment = a
            key = a.file.name
        row.file.name = key
        row.ready = False
        row.digest = digest(data)
        row.save()
    try:
        with transaction.atomic():
            if strategy.startswith("framework"):
                a.save_file(ContentFile(data), len(data))
                a.mark_upload_completed()
                row.attachment = a
                row.file.name = a.file.name
            elif strategy == "field":
                row.file.save(key, ContentFile(data), save=False)
            else:
                if storage.save(key, ContentFile(data)) != key:
                    raise ValueError("unexpected rename")
            row.save()
            if fail:
                raise Interrupted
    except Interrupted:
        return row.file.name
    if strategy.endswith("staged"):
        assert recover(row) == "verified"
    return row.file.name


def deliver(strategy, pk, tenant="north"):
    row = Revision.objects.get(strategy=strategy, pk=pk, tenant=tenant, ready=True)
    with row.file.open("rb") as f:
        data = f.read()
    if row.digest and digest(data) != row.digest:
        raise ValueError("changed")
    return data


for strategy in ("field", "framework", "staged", "framework-staged"):
    rows = Revision.objects.filter(strategy=strategy)
    upload(strategy, 1, b"draft")
    signed = upload(strategy, 2, b"signed")
    pinned = rows.get(number=2).pk
    expected = digest(b"signed")
    upload(strategy, 3, b"corrected")
    receipt = (strategy, pinned, digest(deliver(strategy, pinned)))
    assert receipt == (strategy, pinned, expected)
    print("simulated receipt", backend, receipt)
    try:
        deliver(strategy, pinned, "south")
    except Revision.DoesNotExist:
        pass
    else:
        raise AssertionError("scope")
    key = upload(strategy, 4, b"four", True)
    assert storage.exists(key) and not rows.filter(number=4, ready=True).exists()
    if strategy == "field":
        assert not rows.filter(file=key).exists()
        outcome = "untracked object"
    elif strategy == "framework":
        assert Attachment.objects.filter(file=key, upload_completed_on=None).exists()
        outcome = "pending attachment, business link rolled back"
    else:
        pending = rows.get(number=4, ready=False)
        assert recover(pending) == recover(pending) == "verified"
        if pending.attachment_id:
            assert (
                Attachment.objects.active().filter(pk=pending.attachment_id).count()
                == 1
            )
        assert deliver(strategy, pending.pk) == b"four"
        outcome = "recovered v4 twice, one revision"
        bad = upload(strategy, 5, b"five", True)
        storage.delete(bad)
        pending = rows.get(number=5)
        assert recover(pending) == "missing"
        assert storage.save(bad, ContentFile(b"wrong")) == bad
        assert recover(pending) == "mismatch" and not rows.get(number=5).ready
    storage.delete(signed)
    assert storage.save(signed, ContentFile(b"forged")) == signed
    try:
        value = deliver(strategy, pinned)
    except ValueError:
        assert strategy.endswith("staged")
        changed = "blocked"
    else:
        assert value == b"forged" and not strategy.endswith("staged")
        changed = "returned altered bytes"
    print(backend, strategy, "pinned v2 OK, scope OK,", outcome, changed)
root.cleanup()
