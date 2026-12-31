"""Read-only checks for known reservations. Never infer ownership from object names."""

from copy import copy

from .documents import MissingObject, Unverified, VersionMismatch, _verify
from .versions import latest


def inspect_upload(row, *, verify=True):
    result = dict(
        token=str(row.pk),
        state=row.state,
        created=row.created.isoformat(),
        expected=row.expected,
        head=row.document.head,
    )
    if row.pending_name:
        return dict(result, content="pending_locator", action="recover_locator")
    if not verify:
        return result
    if row.state == "native":
        return dict(result, content="remote", action="resume")
    if row.state == "quarantined":
        return dict(result, content="quarantined", action="isolate")
    if row.state == "staging":
        return dict(
            result, content="partial", action="resume", parts=row.part_set.count()
        )
    if row.state == "reserved":
        return dict(result, content="not_written", action="none")
    if row.state == "writing":
        # Preview the same pinned candidate as finalize without mutating the intent.
        row = copy(row)
        try:
            row.version = latest(row.storage, row.name)
        except ValueError:
            return dict(result, content="unavailable", action="review")
    try:
        _verify(row)
    except (MissingObject, FileNotFoundError):
        check = "missing"
    except VersionMismatch:
        raise
    except Unverified:
        check = "mismatch"
    else:
        check = "verified"
    if row.state in ("cancelled", "published", "reserved"):
        action = "none"
    elif row.document.head != row.expected:
        action = "stale"
    elif check == "verified" and row.state in ("writing", "stored"):
        action = "candidate"
    else:
        action = "review"
    return dict(result, content=check, action=action)
