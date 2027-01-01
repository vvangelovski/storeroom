# Your first signed revision

Start with Python 3.12 or newer. Use a new environment
for this exercise. These commands create temporary media and an in-memory SQLite database.

```sh
python -m venv .venv-django
. .venv-django/bin/activate
python -m pip install "django-storeroom[django]==0.1.0b2"
python -m pip check
```

If you have the [release source](https://github.com/vvangelovski/storeroom/tree/v0.1.0b2), run the automated example from its root. Otherwise skip this command and follow the Python steps below.

```sh
python -I ci/tutorial.py
```

Look for `Verified two revisions and blocked withdrawal` after the verification records.
The runner also checks resumable uploads. A zero exit means all assertions passed.
To walk through the steps yourself, save the Python blocks below in order in one
file and run it once. Each new process starts empty.

## Create an isolated application

```python
from tempfile import TemporaryDirectory
from hashlib import sha256
import django
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management import call_command

files = TemporaryDirectory()
settings.configure(
    SECRET_KEY="trial",
    INSTALLED_APPS=["storeroom"],
    MEDIA_ROOT=files.name,
    DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
)
django.setup()
call_command("migrate", verbosity=0)
```

## Reserve, write and publish

Use a stable request ID and an expected head. Reserve and write outside
the business transaction. In a real app check current permission before
each action and again in the authorization callback.

```python
from storeroom import documents, lifecycle


def store(data, expected):
    intent = documents.reserve(
        tenant="north",
        key="agreement",
        request=f"sign-{expected}",
        expected=expected,
        size=len(data),
        filename="agreement.pdf",
        content_type="application/pdf",
        author="staff:1",
        digest=sha256(data).hexdigest(),
    )
    if intent.state == "reserved":
        documents.write("north", intent.pk, ContentFile(data))
    return documents.finalize(
        "north",
        intent.pk,
        authorize=lambda doc, row: doc.tenant == "north" and doc.key == "agreement",
    )


signed = store(b"signed", 0)
assert signed.upload.author == "staff:1"
assert store(b"signed", 0).pk == signed.pk
assert store(b"corrected", 1).number == 2
```

## Read the exact revision and test a hold

```python
with documents.open_revision("north", "agreement", signed.number) as snapshot:
    assert snapshot.read() == b"signed"
lifecycle.hold("north", signed.upload_id, "review-9", "operator")
try:
    lifecycle.withdraw("north", signed.upload_id, "operator", apply=True)
except documents.Conflict:
    pass
else:
    raise AssertionError("Hold was ignored")
call_command("storeroom", "verify", tenant="north")
print("Verified two revisions and blocked withdrawal")
```

## Resume a separate document

This example sends one final short part twice, then publishes exactly once.
Replace the demonstration policy with a current membership and document check.

```python
from datetime import timedelta
from storeroom import multipart, maintenance

data = b"inspection"
digest = sha256(data).hexdigest()
row = documents.reserve(
    tenant="north",
    key="photo",
    request="first",
    expected=0,
    size=len(data),
    digest=digest,
)
scope = ("north", row.pk)


def allowed(doc, upload):
    return doc.tenant == "north" and doc.key == "photo"


assert multipart.put(*scope, 0, data, digest=digest, authorize=allowed)
assert not multipart.put(*scope, 0, data, digest=digest, authorize=allowed)
assert multipart.status(*scope, authorize=allowed)["received"] == [(0, digest)]
multipart.assemble(*scope, authorize=allowed)
documents.finalize(*scope, authorize=allowed)
assert maintenance.collect(*scope, age=timedelta(), apply=True) == 1
assert maintenance.audit(*scope)["primary"] == "verified"
files.cleanup()
```

For an existing app add storeroom to INSTALLED_APPS, use private storage
and migrate. See [recovery](recovery.md) and [operations](operations.md).

## Troubleshooting

If Django is missing, check the active interpreter and install the extra above.
For missing tables run the setup block before reserving. If a retry conflicts,
compare the request, content digest and expected head with the original operation.
After an interrupted write, [inspect the token](recovery.md) before retrying.
The example authorization is only for synthetic data. Enforce current membership
and document permissions in your application.
