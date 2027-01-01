# 0.1.0a1 candidate and compatibility contract

> Historical release notes. See [current installation and migration](changelog.md).

This is a local prerelease candidate. It has no automatic publication step.
Python 3.12+ and Django 5.2 through 6.x are the target range. Django is
the only required package. The s3 and attachments extras are independent.

## Public surface

| Interface | Contract |
|---|---|
| documents.reserve, write, finalize, cancel | Stable request identity, explicit publication, stale-head rejection, verified recovery |
| documents.open_revision, read_bytes | Exact tenant, key and revision. Withdrawn revisions are hidden. Verification precedes delivery. |
| DocumentField, DocumentCollectionField, scope_form | Explicit logical references and opt-in selection. No upload on save. |
| api.publish, apublish, chunks, import_file | Caller-owned inputs and explicit permissions. Import defaults to preview. |
| multipart and native | Separate protocols. SQL part indices start at zero. S3 indices start at one. |
| lifecycle and policies | Explicit retention, copies, usage and verified placement. No physical purge. |
| workers and management commands | Tenant-scoped operation. Event payloads may gain fields. Ignore unknown keys. |

Treat underscored helpers, internal model state transitions, storage key
layout and the SQL schema as implementation details. Use migrations, never
edit upload states directly. Alpha releases may require code or schema
changes. Review release notes and run the host integration suite before
every upgrade. Keep filenames, request IDs, document keys and tenant IDs
stable. Request IDs are scoped to one tenant and document.

Conflict means the intent or document changed. Reload it before deciding
whether to retry. Unverified includes content failures and scanner rejection.
MissingObject is a subtype. PermissionError means the policy did not explicitly
approve. Provider failures can be ambiguous. Inspect state before reissuing a
write. Never infer an absent object from a timeout.

## Upgrade from dev2

1. Back up SQL and private objects. Test the restore. Stop all writers and
   workers, including older integrations. For dev1 read the [previous
   migration notes](release.md) as well.
2. Apply `python manage.py migrate storeroom`. Migration 0005 adds original
   storage and native session fields, quota rows and the event outbox.
   Older records default to their current alias. If a legacy document moved
   before upgrade, inspect its alias before replaying an old request.
3. Start the new application with quotas, scanner and outbox disabled.
   Verify an existing revision, then roll out each feature consistently on
   every publisher. Provision quotas and a handler before enabling them.
   Existing revisions receive no historical events.
4. To downgrade, stop writes. Complete or abort every native upload, isolate
   quarantines, drain the outbox and export the new tables. Remove dependent
   application migrations first. On a restored copy test reversing to 0004
   before starting dev2. Reversal discards new columns and tables. Never
   roll back SQL while provider work is in flight.

## Milestones and evidence

| Milestones | Evidence |
|---|---|
| M46–M48 | [SQL profile, memory and latency](https://github.com/vvangelovski/storeroom/blob/main/experiments/m70/README.md) |
| M49–M50 | [Multipart adapter](production.md), Moto results, disposable PostgreSQL runner. Live qualification pending. |
| M51–M55 | [Fields, forms, admin, async access and imports](application.md) |
| M56–M60 | [Pinned reuse, placement, quotas and provider migration](production.md) |
| M61–M65 | Transactional events, worker leases, quarantine, repair and [fault tests](https://github.com/vvangelovski/storeroom/blob/main/tests/test_policies.py) |
| M66–M69 | API contract, tenant dashboard, [comparisons](https://github.com/vvangelovski/storeroom/blob/main/experiments/m70/README.md), [contract app](https://github.com/vvangelovski/storeroom/blob/main/examples/contracts/__main__.py) |
| M70 | Local distribution and installation checks. Server and release gates below remain open. |

## Release checklist

- Run Ruff checks and formatting. Run migration drift checks, the standalone
  suite and `python -m examples.contracts` on supported Django versions.
- Install the built wheel in a clean environment. Run `python -I ci/tutorial.py`
  from the checkout. Check that migrations and templates are in the wheel.
- Require the object-store CI job and both PostgreSQL server passes.
  Confirm quota contention, outbox claims, worker exit, native multipart,
  direct uploads, pinned ranges and retention actually ran.
- Use a dedicated Storeroom sandbox for any live S3 claim. Verify versioning,
  least-privilege access, cleanup of abandoned sessions, successful resume
  and exact-version reads. Never use another application's restricted prefix.
  Do not run irreversible retention tests against production.
- Review performance targets and incompatible changes before tagging.
  No PyPI upload or public release is part of these checks.
