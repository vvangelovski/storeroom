"""Short-lived links bound to an authenticated principal and pinned revision."""

import json
from uuid import UUID

from django.conf import settings
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.urls import reverse
from django.utils.cache import patch_cache_control
from django.utils.module_loading import import_string
from django.views.decorators.http import require_safe

from .documents import open_revision, Unverified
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
        revision = Revision.objects.select_related("document").get(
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


@require_safe
def download(request, token):
    try:
        tenant, actor = _scope(request)
        age = getattr(settings, "STOREROOM_DOWNLOAD_SECONDS", 300)
        if type(age) is not int or age < 1:
            raise PermissionDenied
        upload = signing.loads(token, salt=_salt(tenant, actor), max_age=age)
        revision = _authorize(request, tenant, upload_id=UUID(upload))
        snapshot = open_revision(tenant, revision.document.key, revision.number)
    except (
        PermissionDenied,
        signing.BadSignature,
        Unverified,
        FileNotFoundError,
        Revision.DoesNotExist,
    ):
        raise Http404 from None
    response = FileResponse(
        snapshot,
        as_attachment=True,
        filename=f"revision-{revision.number}.bin",
        content_type="application/octet-stream",
    )
    response["X-Content-Type-Options"] = "nosniff"
    response["Referrer-Policy"] = "no-referrer"
    patch_cache_control(response, private=True, no_store=True)
    return response
