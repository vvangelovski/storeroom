import os

import django
from django.core.files.base import ContentFile
from django.core.management import call_command


def main():
    os.environ["DJANGO_SETTINGS_MODULE"] = "examples.demo"
    django.setup()
    from storeroom import documents, lifecycle
    from storeroom.models import Document

    from .models import Order

    call_command("migrate", verbosity=0)
    order = Order.objects.create(
        tenant="buyer",
        **{
            key: Document.objects.create(tenant="buyer", key=key)
            for key in ["quote", "contract"]
        },
    )

    def allow(doc, row):
        return doc.tenant == "buyer" and doc.pk in (order.quote_id, order.contract_id)

    for n, body in enumerate([b"offer", b"corrected"]):
        order.quote.publish(
            ContentFile(body), expected=n, request=str(n), authorize=allow
        )
    signed = order.sign(ContentFile(b"signed"), actor="buyer", authorize=allow)
    try:
        lifecycle.withdraw("buyer", signed.upload_id, "operator", apply=True)
    except documents.Conflict:
        pass
    else:
        raise RuntimeError("Missing legal hold")
    with order.contract.open(1) as stream:
        if stream.read() != b"signed" or order.quote.history().count() != 2:
            raise RuntimeError
    print("Order • two quotes • held signed copy retrieved")


if __name__ == "__main__":
    main()
