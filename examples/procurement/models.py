from django.db import models

from storeroom import lifecycle
from storeroom.fields import DocumentField


class Order(models.Model):
    tenant = models.CharField(max_length=128)
    quote = DocumentField()
    contract = DocumentField()

    def sign(self, file, *, actor, authorize):
        signed = self._meta.get_field("contract").publish(
            self, file, expected=0, request="sign", author=actor, authorize=authorize
        )
        lifecycle.hold(self.tenant, signed.upload_id, f"order-{self.pk}", actor)
        return signed
