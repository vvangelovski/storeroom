import uuid

from django.db import models


class Document(models.Model):
    tenant = models.CharField(max_length=128)
    key = models.CharField(max_length=128)
    head = models.PositiveBigIntegerField(default=0)

    def history(self):
        return self.revision_set.filter(upload__withdrawn=None).order_by("-number")

    def open(self, number):
        from .documents import open_revision

        return open_revision(self.tenant, self.key, number)

    def publish(self, source, **kwargs):
        from .api import publish

        revision = publish(self.tenant, self.key, source, **kwargs)
        self.refresh_from_db(fields=["head"])
        return revision

    class Meta:
        unique_together = (("tenant", "key"),)


class Upload(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(Document, on_delete=models.PROTECT)
    request = models.CharField(max_length=128)
    expected = models.PositiveBigIntegerField()
    storage = models.CharField(max_length=128)
    name = models.CharField(max_length=512)
    version = models.TextField(blank=True, default="")
    restore_source = models.UUIDField(null=True, editable=False)
    pending_name = models.TextField(blank=True, default="")
    native_id = models.TextField(blank=True, default="")
    initial_storage = models.CharField(max_length=128, blank=True, default="")
    filename = models.CharField(max_length=255, blank=True, default="")
    content_type = models.CharField(max_length=128, default="application/octet-stream")
    author = models.CharField(max_length=128, blank=True, default="")
    locked_until = models.DateTimeField(null=True)
    retain_until = models.DateTimeField(null=True)
    withdrawn = models.DateTimeField(null=True)
    withdrawn_by = models.CharField(max_length=128, blank=True, default="")
    digest = models.CharField(max_length=64)
    size = models.PositiveBigIntegerField()
    state = models.CharField(max_length=16, default="reserved")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = (("document", "request"),)


class Revision(models.Model):
    document = models.ForeignKey(Document, on_delete=models.PROTECT)
    number = models.PositiveBigIntegerField()
    upload = models.OneToOneField(Upload, on_delete=models.PROTECT)
    published = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = (("document", "number"),)


class Replica(models.Model):
    upload = models.ForeignKey(Upload, on_delete=models.PROTECT)
    storage = models.CharField(max_length=128)
    name = models.CharField(max_length=512)
    version = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)


class Hold(models.Model):
    upload = models.ForeignKey(Upload, on_delete=models.PROTECT)
    reference = models.CharField(max_length=128)
    actor = models.CharField(max_length=128)
    created = models.DateTimeField(auto_now_add=True)
    released = models.DateTimeField(null=True)
    released_by = models.CharField(max_length=128, blank=True)

    class Meta:
        unique_together = (("upload", "reference"),)


class Part(models.Model):
    stage = models.CharField(max_length=128, default="", blank=True)
    locator = models.TextField(default="", blank=True)
    upload = models.ForeignKey(Upload, on_delete=models.CASCADE)
    number = models.PositiveIntegerField()
    digest = models.CharField(max_length=64)
    data = models.BinaryField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = (("upload", "number"),)


class Quota(models.Model):
    tenant = models.CharField(max_length=128, primary_key=True)
    limit = models.PositiveBigIntegerField()


class Event(models.Model):
    revision = models.OneToOneField(Revision, on_delete=models.PROTECT)
    created = models.DateTimeField(auto_now_add=True)
    delivered = models.DateTimeField(null=True)
    attempts = models.PositiveIntegerField(default=0)
    available = models.DateTimeField(db_index=True)
    lease = models.UUIDField(null=True)

    class Meta:
        indexes = [models.Index(fields=["delivered", "available"])]


class Move(models.Model):
    batch = models.CharField(max_length=128)
    upload = models.ForeignKey(Upload, on_delete=models.PROTECT)
    source = models.JSONField()
    destination = models.CharField(max_length=128)
    copied = models.ForeignKey(Replica, null=True, on_delete=models.PROTECT)
    state = models.CharField(max_length=12, default="planned")

    class Meta:
        unique_together = (("batch", "upload"),)


class RecoveryClearance(models.Model):
    """Only valid for an independently configured restore incident and evidence."""

    tenant = models.CharField(max_length=128, primary_key=True)
    incident = models.CharField(max_length=128)
    digest = models.CharField(max_length=64)


class PendingCopy(models.Model):
    """Unverified alternate save receipt for private operator investigation."""

    upload = models.ForeignKey(Upload, on_delete=models.PROTECT, db_index=False)
    storage = models.CharField(max_length=128)
    name = models.TextField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["upload", "id"], name="storeroom_copy_by_upload")
        ]
