"""Short-lived links bound to an authenticated principal and pinned revision."""

import json
import re
from uuid import UUID

from django.conf import settings
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404, HttpResponse, StreamingHttpResponse
from django.urls import reverse
from django.utils.cache import patch_cache_control
from django.utils.http import content_disposition_header
from django.utils.module_loading import import_string
from django.views.decorators.http import require_safe

from .documents import Unverified, open_revision
from .models import Revision


def _salt(tenant, actor):
    return "storeroom.download.v1:" + json.dumps([tenant, actor], separators=(",", ":"))


def _setting(name):
    value = getattr(settings, name, None)
    return import_string(value) if isinstance(value, str) else value


def _scope(request):
    user = getattr(request, "user", None)
    resolver = _setting("STOREROOM_TENANT")
    if (
        not user
        or not user.is_authenticated
        or user.pk is None
        or not callable(resolver)
    ):
        raise PermissionDenied
    tenant = resolver(request)
    if not isinstance(tenant, str) or not tenant.strip() or len(tenant) > 128:
        raise PermissionDenied
    return tenant, str(user.pk)


def _authorize(request, tenant, **lookup):
    policy = _setting("STOREROOM_CAN_DOWNLOAD")
    if not callable(policy):
        raise PermissionDenied
    try:
        revision = Revision.objects.select_related("document", "upload").get(
            document__tenant=tenant,
            upload__state="published",
            upload__withdrawn=None,
            **lookup,
        )
    except Revision.DoesNotExist:
        raise PermissionDenied from None
    if policy(request, revision) is not True:
        raise PermissionDenied
    return revision


def download_url(request, key, number, *, viewname="storeroom:download"):
    tenant, actor = _scope(request)
    revision = _authorize(request, tenant, document__key=key, number=number)
    token = signing.dumps(str(revision.upload_id), salt=_salt(tenant, actor))
    return reverse(viewname, kwargs={"token": token})


def _span(header, size):
    match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", header)
    if not match or not size or not any(match.groups()):
        raise ValueError
    left, right = match.groups()
    start = int(left) if left else max(0, size - int(right))
    end = min(int(right), size - 1) if left and right else size - 1
    if start > end:
        raise ValueError
    return start, end


def _chunks(stream, length):
    while length:
        chunk = stream.read(min(length, 65536))
        if not chunk:
            raise Unverified("Short range")
        length -= len(chunk)
        yield chunk


def _response(request, revision):
    from .versions import feature

    row = revision.upload
    filename = row.filename or f"revision-{revision.number}.bin"
    # Only applications which validated the type may opt into serving it.
    mime = (
        row.content_type
        if row.content_type in getattr(settings, "STOREROOM_DOWNLOAD_TYPES", ())
        else "application/octet-stream"
    )
    header = (
        request.headers.get("Range")
        if request.method == "GET" and "If-Range" not in request.headers
        else None
    )
    if not header:
        snapshot = open_revision(
            revision.document.tenant, revision.document.key, revision.number
        )
        response = FileResponse(
            snapshot, as_attachment=True, filename=filename, content_type=mime
        )
    else:
        try:
            start, end = _span(header, row.size)
        except ValueError:
            return HttpResponse(
                status=416, headers={"Content-Range": f"bytes */{row.size}"}
            )
        if row.version and row.storage in getattr(
            settings, "STOREROOM_PINNED_RANGES", ()
        ):
            stream = feature(row.storage, "range_read")(
                row.name, row.version, start, end
            )
        else:
            from contextlib import closing

            snapshot = open_revision(
                revision.document.tenant, revision.document.key, revision.number
            )
            snapshot.seek(start)
            stream = closing(snapshot)
        length = end - start + 1
        response = StreamingHttpResponse(
            RangeBody(stream, length), status=206, content_type=mime
        )
        response["Content-Disposition"] = content_disposition_header(True, filename)
        response["Content-Length"] = str(length)
        response["Content-Range"] = f"bytes {start}-{end}/{row.size}"
    response["Accept-Ranges"] = "bytes"
    return response


class RangeBody:
    def __init__(self, source, length):
        self.source = source
        self.stream = source.__enter__()
        self.length = length

    def __iter__(self):
        return _chunks(self.stream, self.length)

    def close(self):
        self.source.__exit__(None, None, None)


@require_safe
def download(request, token):
    try:
        tenant, actor = _scope(request)
        age = getattr(settings, "STOREROOM_DOWNLOAD_SECONDS", 300)
        if type(age) is not int or age < 1:
            raise PermissionDenied
        upload = signing.loads(token, salt=_salt(tenant, actor), max_age=age)
        revision = _authorize(request, tenant, upload_id=UUID(upload))
        response = _response(request, revision)
    except (
        PermissionDenied,
        signing.BadSignature,
        Unverified,
        FileNotFoundError,
        Revision.DoesNotExist,
    ):
        raise Http404 from None
    response["X-Content-Type-Options"] = "nosniff"
    response["Referrer-Policy"] = "no-referrer"
    patch_cache_control(response, private=True, no_store=True)
    return response
