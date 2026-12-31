"""Opt-in browser workflows. Host policies resolve each target."""

import json
from hashlib import sha256

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import render
from django.urls import path
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from . import api
from . import documents as d
from . import multipart as mp
from .downloads import _authorize, _scope, _setting
from .models import Revision, Upload


def view(fn):
    return transaction.non_atomic_requests(
        never_cache(csrf_protect(require_http_methods(["GET", "POST"])(fn)))
    )


@view
def files(request):
    tenant, actor = _scope(request)
    resolver = _setting("STOREROOM_FILE_TARGET")
    if not callable(resolver):
        raise PermissionDenied
    limit = getattr(settings, "STOREROOM_MAX_BYTES", 10485760)
    if request.method == "GET":
        return render(
            request, "storeroom/files.html", {"limit": limit, "chunk": mp.CHUNK}
        )
    try:
        form = request.POST
        name = form["name"]
        target = resolver(request, name)
        if not target:
            raise PermissionDenied
        key, expected = target

        def allowed(doc, row):
            return (
                _scope(request) == (tenant, actor)
                and resolver(request, name) == (doc.key, row.expected)
                and row.author == actor
            )

        size = int(form["size"])
        if size > limit:
            return JsonResponse({}, status=413)
        identity = json.dumps([actor, name, form["digest"], expected])
        row = d.reserve(
            tenant=tenant,
            key=key,
            expected=expected,
            request=sha256(identity.encode()).hexdigest(),
            digest=form["digest"],
            size=size,
            filename=name,
            author=actor,
            authorize=allowed,
        )
        args = (tenant, row.pk)
        if row.state in ("reserved", "staging"):
            if "part" in form:
                data = request.FILES["block"].read(mp.CHUNK + 1)
                mp.put(
                    *args,
                    int(form["part"]),
                    data,
                    digest=form["checksum"],
                    authorize=allowed,
                )
            if "finish" not in form:
                return JsonResponse(mp.status(*args, authorize=allowed))
            mp.assemble(*args, authorize=allowed)
        return JsonResponse({"revision": d.finalize(*args, authorize=allowed).number})
    except (ValueError, KeyError):
        return JsonResponse({}, status=400)
    except PermissionError:
        raise PermissionDenied from None
    except (d.Conflict, d.Unverified, Revision.DoesNotExist, Upload.DoesNotExist):
        return JsonResponse({}, status=409)


@view
def history(request, document):
    tenant, actor = _scope(request)
    policy = _setting("STOREROOM_CAN_RESTORE")

    def source(number):
        return _authorize(request, tenant, document_id=document, number=number)

    try:
        if request.method == "POST":
            rev = source(int(request.POST["number"]))
            expected = int(request.POST["expected"])

            def allowed(*args):
                return (
                    callable(policy)
                    and _scope(request) == (tenant, actor)
                    and policy(request, source(rev.number)) is True
                )

            if not allowed():
                raise PermissionDenied
            identity = sha256(
                json.dumps(["restore", actor, expected, rev.number]).encode()
            ).hexdigest()
            api.restore(
                rev,
                expected=expected,
                request=identity,
                authorize=allowed,
                author=actor,
            )
            return HttpResponseRedirect(request.path)
        can_read = _setting("STOREROOM_CAN_DOWNLOAD")
        if not callable(can_read):
            raise PermissionDenied
        rows = (
            Revision.objects.select_related("upload", "document")
            .filter(
                upload__state="published",
                document_id=document,
                document__tenant=tenant,
                upload__withdrawn=None,
            )
            .order_by("-number")
        )
        visible = []
        for rev in rows[:100]:
            if can_read(request, rev) is not True:
                continue
            visible.append((rev, callable(policy) and policy(request, rev) is True))
        if not visible:
            raise PermissionDenied
        comparison = None
        if "left" in request.GET:
            a, b = (source(int(request.GET[k])) for k in ("left", "right"))
            comparison = (
                "Same recorded content"
                if a.upload.digest == b.upload.digest
                else "Different recorded content"
            )
        return render(
            request, "storeroom/history.html", dict(rows=visible, comparison=comparison)
        )
    except (KeyError, ValueError, OverflowError):
        return JsonResponse({}, status=400)
    except PermissionError:
        raise PermissionDenied from None
    except (d.Conflict, d.Unverified, Revision.DoesNotExist, Upload.DoesNotExist):
        return JsonResponse({}, status=409)


urlpatterns = [path("files/", files), path("history/<int:document>/", history)]
