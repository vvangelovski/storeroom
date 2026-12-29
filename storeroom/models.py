import uuid
from django.db import models


class Document(models.Model):
    tenant = models.CharField(max_length=128)
    key = models.CharField(max_length=128)
    head = models.PositiveBigIntegerField(default=0)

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
