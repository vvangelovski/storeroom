"""Opt-in Django integrations. No upstream package imported at app startup."""

import json
from hashlib import sha256

from django.db import transaction

from ..documents import Unverified, finalize, open_revision
from ..models import Revision


@transaction.atomic
def publish(tenant, token, *, authorize, routes):
    """Use on every revision of a new stream. Supply deterministic, side-effect-free routes."""
    from ledgerroom import Event
    from ledgerroom.django.store import DjangoStore
    from mailroom.planner import enqueue

    rev = finalize(tenant, token, authorize=authorize)
    upload = rev.upload
    ref = dict(document=rev.document.key, revision=rev.number, digest=upload.digest)
    identity = f"storeroom:{upload.pk}"
    stream = "storeroom:" + sha256(rev.document.key.encode()).hexdigest()
    DjangoStore().append(
        Event(
            tenant,
            stream,
            rev.number,
            identity,
            "document.published.v1",
            json.dumps(ref, sort_keys=True),
        )
    )
    enqueue(
        tenant=tenant,
        source="storeroom",
        event_id=identity,
        event=ref,
        routes=lambda: routes(ref),
    )
    return rev


def open_reference(tenant, ref, *, authorize):
    revision = Revision.objects.select_related("document", "upload").get(
        document__tenant=tenant,
        document__key=ref["document"],
        number=ref["revision"],
        upload__withdrawn=None,
    )
    if authorize(revision) is not True:
        raise PermissionError
    if revision.upload.digest != ref["digest"]:
        raise Unverified("Reference mismatch")
    return open_revision(tenant, ref["document"], ref["revision"])
