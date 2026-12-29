"""Trusted device synchronization boundary. Bind scope in the host application."""

from .. import documents


def submit(
    *,
    tenant,
    key,
    request_id,
    expected,
    digest,
    size,
    content,
    authorize,
    storage="default",
    filename="",
    content_type="application/octet-stream",
    author="",
):
    if authorize(tenant, key, expected) is not True:
        raise PermissionError
    intent = documents.reserve(
        tenant=tenant,
        key=key,
        request=request_id,
        expected=expected,
        digest=digest,
        size=size,
        storage=storage,
        filename=filename,
        content_type=content_type,
        author=author,
    )
    if intent.state == "reserved":
        documents.write(tenant, intent.pk, content)
    return documents.finalize(
        tenant,
        intent.pk,
        authorize=lambda doc, row: authorize(doc.tenant, doc.key, row.expected),
    )
