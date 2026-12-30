from hashlib import sha256

from django.db import models

from storeroom import documents as d
from storeroom import multipart as mp
from storeroom.fields import DocumentField


class Equipment(models.Model):
    tenant = models.CharField(max_length=128)
    photos = DocumentField()

    def sync(self, device_request, data, expected, *, authorize, disconnect=False):
        if self.photos.tenant != self.tenant:
            raise PermissionError
        row = d.reserve(
            tenant=self.tenant,
            key=self.photos.key,
            size=len(data),
            digest=sha256(data).hexdigest(),
            expected=expected,
            request=device_request,
            filename="damage.png",
            content_type="image/png",
            authorize=authorize,
        )
        args = self.tenant, row.pk
        if row.state in ("reserved", "staging"):
            seen = dict(mp.status(*args, authorize=authorize)["received"])
            for index, start in enumerate(range(0, len(data), mp.CHUNK)):
                if index in seen:
                    continue
                block = data[start : start + mp.CHUNK]
                mp.put(
                    *args,
                    index,
                    block,
                    digest=sha256(block).hexdigest(),
                    authorize=authorize,
                )
                if disconnect:
                    return None
            mp.assemble(*args, authorize=authorize)
        return d.finalize(*args, authorize=authorize)
