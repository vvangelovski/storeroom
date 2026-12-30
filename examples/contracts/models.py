from django.db import models

from storeroom.fields import DocumentCollectionField, DocumentField


class Contract(models.Model):
    tenant = models.CharField(max_length=128)
    agreement = DocumentField()
    evidence = DocumentCollectionField(blank=True)
    legacy = models.FileField(blank=True)
