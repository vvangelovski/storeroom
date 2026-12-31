from hashlib import sha256

from django.db import models, transaction

from storeroom import documents, lifecycle
from storeroom.fields import DocumentField


class Order(models.Model):
    tenant = models.CharField(max_length=128)
    quote = DocumentField()
    contract = DocumentField()

    def sign(self, file, *, actor, authorize):
        if self.contract.tenant != self.tenant:
            raise PermissionError
        digest = sha256()
        for block in file.chunks():
            digest.update(block)
        file.seek(0)
        row = documents.reserve(
            tenant=self.tenant,
            key=self.contract.key,
            expected=0,
            request="sign",
            author=actor,
            authorize=authorize,
            digest=digest.hexdigest(),
            size=file.size,
        )
        if row.state == "reserved":
            documents.write(self.tenant, row.pk, file)
        with transaction.atomic():
            signed = documents.finalize(self.tenant, row.pk, authorize=authorize)
            lifecycle.hold(self.tenant, signed.upload_id, f"order-{self.pk}", actor)
            return signed
