"""CSRF-protected upload view for an authenticated site."""

from hashlib import sha256

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from ..documents import Conflict, Unverified
from ..downloads import _scope, _setting
from .fieldroom import submit


@transaction.non_atomic_requests
@require_POST
@csrf_protect
def upload(request):
    tenant, actor = _scope(request)
    resolver = _setting("STOREROOM_UPLOAD_TARGET")
    if not callable(resolver):
        raise PermissionDenied
    target = resolver(request)
    if not target:
        raise PermissionDenied
    key, expected = target
    request_id = request.POST.get("request_id", "")
    content = request.FILES.get("file")
    if not content or not request_id.strip() or len(request_id) > 128:
        return JsonResponse({"error": "invalid"}, status=400)
    if content.size > getattr(settings, "STOREROOM_MAX_BYTES", 10485760):
        return JsonResponse({"error": "too_large"}, status=413)
    checksum = sha256()
    for chunk in content.chunks():
        checksum.update(chunk)
    content.seek(0)
    try:
        revision = submit(
            tenant=tenant,
            key=key,
            request_id=sha256(
                f"{len(actor)}:{actor}:{request_id}".encode()
            ).hexdigest(),
            expected=expected,
            digest=checksum.hexdigest(),
            size=content.size,
            content=content,
            filename=content.name,
            author=actor,
            authorize=lambda t, k, n: (
                _scope(request) == (tenant, actor) and resolver(request) == (k, n)
            ),
        )
    except ValueError:
        return JsonResponse({"error": "invalid"}, status=400)
    except PermissionError:
        raise PermissionDenied from None
    except (Conflict, Unverified):
        return JsonResponse({"error": "conflict"}, status=409)
    return JsonResponse({"revision": revision.number})
