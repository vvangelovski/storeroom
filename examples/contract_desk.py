"""Reinstate the signed terms of synthetic freight agreement CT42."""

import os
from hashlib import sha256
from io import BytesIO

from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage

from .desk import require, start

SIGNED = b"CT42 | Harbor Freight | net 30 | signed by Lin and Jo"
DRAFT = b"CT42 | Harbor Freight | net 60 | pending"
KEY = "CT42"


def allowed(doc, row):
    return (doc.tenant, doc.key, row.author) == ("port", KEY, "clerk")


def main():
    action = start(
        "contracts", ["crash", "sign", "amend", "viewer", "restore", "tamper", "check"]
    )
    from storeroom import api, lifecycle
    from storeroom import documents as d
    from storeroom.models import Revision

    if action in ("crash", "sign"):
        row = d.reserve(
            tenant="port",
            key=KEY,
            request="signed",
            expected=0,
            size=len(SIGNED),
            digest=sha256(SIGNED).hexdigest(),
            authorize=allowed,
            author="clerk",
        )
        if row.state == "reserved":
            d.write("port", row.pk, ContentFile(SIGNED))
            if action == "crash":
                print("stored before publication", flush=True)
                os._exit(73)
        revision = d.finalize("port", row.pk, authorize=allowed)
        require(revision.number == 1)
        lifecycle.hold("port", row.pk, "review", "clerk")
        print("signed 1 held")
        return

    actor = "viewer" if action == "viewer" else "clerk"

    def can_restore(doc, row):
        return actor == "clerk" and allowed(doc, row)

    pinned = Revision.objects.get(
        document__tenant="port", document__key=KEY, number=1, upload__request="signed"
    )
    if not can_restore(pinned.document, pinned.upload):
        raise SystemExit(f"{actor} cannot restore")
    require(pinned.upload.hold_set.filter(reference="review", released=None).exists())
    require(d.read_bytes("port", KEY, 1) == SIGNED)

    def restore():
        return api.restore(
            pinned, expected=2, request="reinstate", authorize=can_restore, author=actor
        )

    if action == "amend":
        print(
            "draft",
            api.publish(
                "port",
                KEY,
                BytesIO(DRAFT),
                expected=1,
                request="draft",
                authorize=allowed,
                author="clerk",
            ).number,
        )
    elif action == "tamper":
        # Substitute a damaged read without overwriting the signed original.
        from unittest.mock import patch

        with patch.object(
            FileSystemStorage,
            "_open",
            return_value=ContentFile(SIGNED.replace(b"30", b"90")),
        ):
            try:
                restore()
            except d.Unverified:
                print("altered read refused")
                return
        raise RuntimeError("Accepted tampering")
    elif action == "restore":
        print("reinstated", restore().number)
    else:
        require(pinned.document.head == 3 and Revision.objects.count() == 3)
        require(
            d.read_bytes("port", KEY, 2) == DRAFT
            and d.read_bytes("port", KEY, 3) == SIGNED
        )
        require(
            Revision.objects.get(
                document=pinned.document, number=3
            ).upload.restore_source
            == pinned.upload_id
        )
        try:
            lifecycle.withdraw("port", pinned.upload_id, "clerk")
        except d.Conflict:
            print("CT42 signed draft signed | withdrawal blocked")
            return
        raise RuntimeError("Missing protection")


if __name__ == "__main__":
    main()
