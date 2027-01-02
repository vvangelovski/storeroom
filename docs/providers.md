# Qualify a provider for release

Inspection makes network requests and can cost money. A successful local emulator run is evidence for
the application flow only. Never use a production account, data or bucket.

For AWS and Google start with [manual federation](#manual-federation).
The generic runner below is for Hetzner, Azure and R2 only.

## Live results

On January 2, 2027, both private sandboxes passed inspection and a separately
approved write using GitHub OpenID Connect (OIDC). Each probe read back the
exact object version or generation and compared its bytes with the original.

| Provider | Inspection | Write and readback | Cleanup |
| --- | --- | --- | --- |
| AWS S3 | [Run #4](https://github.com/vvangelovski/storeroom/actions/runs/53262400184) | [Run #8](https://github.com/vvangelovski/storeroom/actions/runs/53265289216) at `383e67a`, 105 bytes | Automatic. The probe returned `verified-clean`. A separate S3 console check with versions visible found no objects or delete markers. |
| Google Cloud Storage | [Run #3](https://github.com/vvangelovski/storeroom/actions/runs/53262308359) | [Run #6](https://github.com/vvangelovski/storeroom/actions/runs/53263089472) at `9cd568b`, 62 bytes | Manual. After `readback verified`, the operator removed the recorded generation and confirmed that the live and noncurrent listing was empty. |

**How to interpret a green run.** The Google identity cannot delete objects.
A successful Google job still needs [operator cleanup](#google-cloud-storage).
On AWS, look for `verified-clean` after the receipts. The probe checks the
delete response and lists versions, delete markers and multipart uploads again.

Earlier AWS [run #5](https://github.com/vvangelovski/storeroom/actions/runs/53262711104)
stopped after recording a version. [Run #7](https://github.com/vvangelovski/storeroom/actions/runs/53264564711)
reported `NotImplemented` during deletion. Both required manual cleanup.
[PR #10](https://github.com/vvangelovski/storeroom/pull/10) kept the ETag
condition on readback and sent the exact version ID and expected owner on
deletion. Run #8 verified that path.

These are single-object checks of the development probes. Multipart resume,
Django recovery, cross-provider migration and sustained load still need
separate testing. Azure, Hetzner Object Storage and R2 have no live results
in this review.

## Prepare a trial

1. Ask the sandbox owner for a pre-existing, private, empty test bucket or
   container in an isolated account or project. Its name must be
   `storeroom-test-` plus 8–32 lowercase letters or digits. Never change
   a production policy to pass a test. Check expiry, version storage,
   minimum billing periods, API calls, transfer charges and the cleanup owner.
2. Review effective permissions with the owner. For S3 allow bucket metadata,
   version and multipart listing, and only the trial prefix
   `storeroom-trial/*` for object writes, reads, version reads and deletion
   of exact versions. Deny bucket creation, policy changes, retention overrides
   and other buckets. Use a separate identity for each sandbox. If the
   provider cannot scope access sufficiently, stop. The script cannot prove
   the identity lacks privileges elsewhere.
3. On a clean runner use `python -m pip install '.[s3]'` or the extra below.
   Disable ambient profiles and endpoint overrides. Keep all credentials
   in protected, short-lived runner injection. Never put them in commands,
   files in the checkout, shell tracing or evidence. Set TRIAL_BUCKET,
   PROVIDER and provider-specific variables. Only after the review set
   SCOPE_REVIEW to `private-empty-least-privilege`.
4. Request inspection approval for the exact provider and bucket. With
   WRITE unset or false and APPROVE set to `inspect/PROVIDER/TRIAL_BUCKET`
   (substitute both values), run `python -m ci.provider`. Expect a random
   trial prefix and status `inspect`. No write permission is established.
5. For a separately approved write use WRITE=true and APPROVE set to
   `write/PROVIDER/TRIAL_BUCKET`. Repeat the command with a 10-minute limit.
   The probe stages synthetic bytes, retries a part, publishes, rejects a
   different tenant, moves to temporary disk and rolls back. Each invocation
   gets a new prefix. Save only provider, region, build, prefix, time,
   destination and status. Features in the report are declared capabilities,
   not evidence of retention, presigning or range support.

Alternatively use the manually dispatched [CI workflow](ci.md) on main.
Protect each environment with required reviewers. The approval input must
match the selected operation, provider and bucket exactly.

## Manual federation

Use the protected **Live provider qualification** workflow only after
separate live authorization. These checks cover one small storage object.
They do not exercise Django migration or cross-provider recovery. Both
jobs use GitHub OpenID Connect (OIDC) to obtain short-lived access.
Never provide access keys, Google key files or a local login.

### Practice without an account

From a trusted checkout root with Python 3.12+ run the following in a
POSIX shell. The tests use invented identities and storage responses.
Plain Python runs the gates and reconciliation. The optional PyYAML,
Django, boto3 and google-auth packages enable workflow and SDK checks.

```sh
python -B -m unittest tests.test_aws_oidc tests.test_gcs
```

Expect 20 tests and OK. Check the skip count before relying on coverage.
The tests remove their temporary files. Try the [S3 comparison](provider-rehearsal.md) or the Google
[cleanup rehearsal](#rehearse-offline) to practice comparing receipts.

### Protect the jobs

1. Have an administrator review the workflow, pinned authentication
   actions, other actions, package dependencies and checked-out code.
   Use fresh hosted runners. Every step in either protected job has
   token permission, including setup and installation. Require branch
   review and independent environment approval, prevent self-approval,
   restrict deployments to main and disable bypass. No debug tracing,
   credential exports to later jobs, file caches or artifact uploads.
2. Require GitHub issuer `https://token.actions.githubusercontent.com`,
   repository `vvangelovski/storeroom`, ref `refs/heads/main`, event
   `workflow_dispatch` and workflow reference
   `vvangelovski/storeroom/.github/workflows/providers.yml@refs/heads/main`.
   Match the environment subject and audience below. Check the cloud
   trust policy independently. An environment subject alone does not
   bind a workflow or branch. Enforce restrictions in GitHub as well as
   supported cloud conditions. If another workflow could assume the
   identity, keep the job closed.
3. Review the variables below in each named environment. Never share
   identities or store trial keys. Leave `SCOPE_REVIEW` unset while held.
   Both jobs require the exact value `private-empty-least-privilege`
   following independent review of effective permissions, exclusive use,
   empty history, cleanup authority and cost. No fallback applies.
4. For a future approved run choose **Actions → Live provider qualification
   → Run workflow**, main, the exact provider and inspection approval.
   Leave write unchecked. Approve only the intended environment. Expect
   `inspect`. A write requires a new run, separate approval text and
   the checked write box. Record the run ID, attempt and redacted receipt
   lines. Never copy action outputs or runner files.

### Stop or roll back

On a rejected input, inspect the selected branch, protected variables
and approval spelling. On identity errors, check the exact trust mapping
and pinned action format offline. Do not retry with static credentials.
To suspend access, withhold approvals, clear the scope review, disable
dispatch and have the owner revoke the trust binding and address active
sessions. A cancellation can interrupt cleanup. Freeze writers and
reconcile inventory before another run. Roll back workflow changes only
to a reviewed closed configuration.

## AWS S3

Use environment `storeroom-aws`, audience `sts.amazonaws.com` and subject
`repo:vvangelovski/storeroom:environment:storeroom-aws`. Review the
following environment variables.

| Variable | Required value |
| --- | --- |
| AWS_ROLE_ARN | `arn:aws:iam::512567336087:role/StoreroomGitHubS3Test` |
| TRIAL_OWNER | `512567336087` |
| TRIAL_REGION | `eu-north-1` |
| TRIAL_ENDPOINT | `https://s3.eu-north-1.amazonaws.com` |
| TRIAL_BUCKET | `storeroom-test-aws2027abc` |

1. Check versioning, public access blocks, lock configuration and permission
   to list versions and multipart uploads. Limit object permissions to
   GetObject, GetObjectVersion, PutObject and DeleteObjectVersion under
   `storeroom-trial/*/storeroom/*` in that bucket. No DeleteObject,
   bulk cleanup, bucket changes or retention overrides.
2. Select `aws` and `inspect/aws/storeroom-test-aws2027abc`. The AWS
   credentials action v6.3.3 requests 900 seconds. The probe checks the
   caller account and exact role session for this run and attempt.
   Redirects, owner mismatch, default retention, missing access or
   nonempty version, marker or upload inventory stop the trial.
3. A separately authorized `write/aws/storeroom-test-aws2027abc` run
   repeats inspection and conditionally creates one random key. The first
   JSON line reserves the name with a null version. The next records the
   returned version, expected size and SHA-256. The probe checks the sole
   latest version, reads those exact bytes and checks inventory again.
   The read uses both the version ID and `If-Match`. After rechecking
   the ETag and latest version, the probe deletes only the exact version
   with the expected owner. It omits `If-Match` on DELETE because
   [S3 conditional deletes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-deletes.html)
   evaluate the current object. It never falls back to deleting by key.
   The probe requires the returned version and empty final inventory for
   `verified-clean`.
4. A timeout, mismatch or missing version means pending operator review.
   Look for `AWS probe failed: stage=... reason=...` in the job log.
   For example, `delete-version` means the delete request failed or its
   result is unknown. A `final-inventory` failure means the probe could
   not confirm an empty bucket after receiving the delete response.
   Neither is safe to retry blindly. Check the exact version first.
   Preserve both lines where available. Never infer ownership from the
   prefix. A final list cannot exclude a later write. Keep other writers
   out, check audit records and independently compare versions, markers,
   upload sessions and bytes. Only an authorized owner may resolve an
   interrupted run after proving the exact key and version. Never retry
   deletion without first verifying the version and matching ETag.

## Hetzner Object Storage

1. Set PROVIDER=hetzner. Use a reviewed pair such as TRIAL_REGION=fsn1
   and TRIAL_ENDPOINT=https://fsn1.your-objectstorage.com. The allowlist
   also accepts nbg1 and hel1 with matching hostnames. Use the bucket
   owner's canonical ACL ID for TRIAL_OWNER. Inject only dedicated
   TRIAL_ACCESS_KEY and TRIAL_SECRET_KEY for the isolated project.
2. Confirm private policies independently. Inspection requires versioning,
   an owner-only ACL, version and multipart inventory and a readable
   lock configuration with no default retention or an explicit absence
   response. Unsupported APIs are a hold. Do not weaken the checks.
3. Run the separately approved write and require `verified-clean` with
   interrupted_read true. Check project base charges, object storage and
   outgoing traffic. Verify cleanup independently. Compatibility of these
   API requirements with the selected service remains unverified.

## Azure Blob Storage

1. Install `python -m pip install '.[azure]'`. Use PROVIDER=azure,
   AZURE_ACCOUNT for a test storage account and TRIAL_BUCKET for its
   private container. Enable readable blob versions in advance. Have the
   owner verify account network restrictions, no anonymous access, empty
   inventory, retention and soft-delete policy.
2. Inject an expiring container-scoped AZURE_SAS with only required read,
   create and write access. Assign listing and version cleanup to the
   operator. Run inspection and then the approved write. Inspection checks
   configuration and existence only. Expect `manual-cleanup` on write.
3. Review the prefix in the container, remove only identified trial blobs,
   snapshots and versions, and account for retained soft-deleted copies.
   Record request, egress and retained-storage costs. Keep the gate open
   until the owner confirms the final inventory.

## Google Cloud Storage

Follow [manual federation](#manual-federation) first. Each new run requires fresh approval.
The generic runner refuses GCS.
This separate probe covers one synthetic create and pinned readback only.
Django recovery remains unqualified.

### Rehearse offline

At the checkout root with Python 3.12+ run the approval tests and compare
two disposable fixtures. PyYAML and google-auth enable optional checks.

```sh
(
  set -e
  d=$(mktemp -d)
  python - "$d" <<'PY'
import json, sys
from pathlib import Path
from ci.gcs import receipt
root = Path(sys.argv[1])
r = receipt("storeroom-trial/" + "a"*32, 7)
(root/"manifest").write_text(json.dumps(r))
(root/"inventory").write_text(json.dumps([r]))
PY
  python -m ci.gcs verify storeroom-trial/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa "$d/manifest" "$d/inventory"
  rm "$d/manifest" "$d/inventory"
  rmdir "$d"
)
```

Expect `pending-operator`. These files
agree by construction. Never derive real inventory from the manifest.

### Future authorization gates

1. The Google auth v3.1.0 action creates a temporary external account
   file and removes it after the job. The probe accepts only that output
   in the workspace with the expected GitHub request URL and header,
   token exchange endpoint and exact service account impersonation URL.
   The GitHub audience is `https://iam.googleapis.com/` followed by the
   full provider variable below. The file audience starts with
   `//iam.googleapis.com/` instead. Never print the file. Unknown formats,
   proxies, endpoint overrides or ambient credentials require investigation.
2. Require independent reviewers for storeroom-gcs. Verify issuer, audience
   and cloud binding conditions for vvangelovski/storeroom, refs/heads/main,
   workflow_dispatch, subject
   `repo:vvangelovski/storeroom:environment:storeroom-gcs` and workflow_ref
   `vvangelovski/storeroom/.github/workflows/providers.yml@refs/heads/main`.
   Every step in this job can request an ID token.
3. Confirm protected variables GCP_WORKLOAD_IDENTITY_PROVIDER
   `projects/297851441530/locations/global/workloadIdentityPools/storeroom-github/providers/github-actions`,
   GCP_SERVICE_ACCOUNT `storeroom-ci@storeroom-testing.iam.gserviceaccount.com`
   and TRIAL_BUCKET `storeroom-test-gcp2027abc`. Require bucket-only Object
   Viewer and Creator without deletion or administration. Check inherited
   permissions, public access prevention, historical listing, exclusive use
   and costs externally. Creator may write outside the random prefix.
   Listing cannot prove IAM scope or exclude soft-deleted objects.
4. Only after independent scope review could the exact review value above
   be accepted. Future manual inspection requires
   `inspect/gcs/storeroom-test-gcp2027abc` with writes off. Expect `inspect`
   after empty live and historical listing. Separate approval
   `write/gcs/storeroom-test-gcp2027abc` and explicit write opt-in repeat
   that check before creation with generation match zero. The probe checks
   the sole generation before and after the pinned download. Expect
   `readback verified` and a JSON receipt. Preserve original run identity,
   prefix and receipt. A lost reply can leave a null generation. Stop there.

### Operator cleanup only

1. Freeze writers and confirm exclusive ownership from creation audit events.
   Receipts give expected size and SHA-256 even on failure. Obtain independent
   all-version inventory of the bucket. Measure raw bytes for each generation.
   Supply a JSON array with bucket, prefix, name, integer generation, integer
   size, lowercase sha256 and status `pending-operator` per object. Run the
   verify command above with the original prefix, single receipt and actual
   inventory paths. Stop on missing evidence, drift, extra generations or
   uncertain ownership. Matching files alone prove no authority.
2. Under separate approval an authorized human must recheck inventory and
   request deletion of the exact recorded name with **both** generation and
   ifGenerationMatch set to the recorded number. Stop on precondition failure.
   Never delete by prefix or grant CI deletion.
3. Re-list live and noncurrent generations and record independent evidence.
   Check soft delete retention and billing separately. Versioning may retain
   older data and lifecycle rules may spare live objects or run later.
   Keep the incident open until all residuals are accounted for.

## AWS to Hetzner

This live pair remains held. The generic runner rejects AWS and peer
credentials. Do not put Hetzner secrets in the AWS job. Use the
[local recovery checks](qualification.md) for simulation only.

## Cleanup and failure handling

AWS and Hetzner writes check a single exact key and version against the
receipt before deletion. Success requires an empty version, delete marker
and multipart inventory afterwards. On error the probe stops. Never assume
cleanup ran. Freeze new attempts and compare every listed version, marker
and unfinished upload with the captured prefix and independent request
records. Have the authorized owner remove only proven trial versions and
abort only identified trial uploads. Never bulk-delete or bypass holds.
Recheck inventory, record unresolved charges or retention, then expire access.
