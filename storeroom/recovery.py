"""Read-only checks for known reservations. Never infer ownership from object names."""

from .documents import _verify, MissingObject, Unverified


def inspect_upload(row, *, verify=True):
    result = dict(
        token=str(row.pk),
        state=row.state,
        created=row.created.isoformat(),
        expected=row.expected,
        head=row.document.head,
    )
    if not verify:
        return result
    if row.state == "reserved":
        return dict(result, content="not_written", action="none")
    try:
        _verify(row)
    except (MissingObject, FileNotFoundError):
        check = "missing"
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
