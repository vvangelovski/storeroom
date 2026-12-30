from django.db import models
from django_cleanup.cleanup import select
from versatileimagefield.fields import VersatileImageField


class Plain(models.Model):
    file = models.FileField()


@select
class Clean(models.Model):
    file = models.FileField()


class Photo(models.Model):
    file = VersatileImageField()


class Checked(models.Model):
    file = models.FileField()
    backup = models.FileField()
    digest = models.CharField(max_length=64)
    key = models.CharField(max_length=64)
    revision = models.PositiveIntegerField()

    class Meta:
        unique_together = (("key", "revision"),)
