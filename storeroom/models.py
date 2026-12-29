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
