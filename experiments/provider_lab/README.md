# M95 offline storage conformance lab

Phase 1 research only, based on 491e9e38d5aeb1b0f0d03c0b171a1194e21f4d81. [Predictions](PLAN.md) and [ranked witnesses](FINDINGS.md) accompany the runnable cases. No live certification for any row. Passing a characterization means the stated observation reproduced, including the suspected failure.

## Run locally

From the repository root in the isolated checkout, use Python 3.13.18, Django 5.2.20, Ruff 0.17.8 and mypy 2.5.0. No provider SDK, environment credentials, cloud account or service is required. Do not substitute project settings. The lab installs private aliases, temporary storage and SQLite in memory. The shell below uses one job at a time.

```sh
set -e
export PATH=/runstate/home/tools/bin:$PATH PYTHONDONTWRITEBYTECODE=1 RAYON_NUM_THREADS=1
unset STOREROOM_PG STOREROOM_S3
lab=experiments/provider_lab
(cd "$lab" && sha256sum -c SHA256SUMS)
ruff check "$lab"
ruff format --check "$lab"
mypy --strict --cache-dir=/tmp/provider-types "$lab/model.py" "$lab/normalize.py"
out=$(mktemp -d)
for n in 1 2; do
  python -m django test --settings=experiments.provider_lab.settings --parallel=1 experiments.provider_lab.cases -v 2 > "$out/$n.raw" 2>&1 || { cat "$out/$n.raw"; exit 1; }
  python "$lab/normalize.py" "$out/$n.raw" > "$out/$n.txt"
  cmp "$out/$n.txt" "$lab/results.txt"
  sha256sum "$out/$n.txt"
done
python -m django test --settings=tests.settings --parallel=1 tests.test_hardening tests.test_recovery tests.test_resumable.Disaster tests.test_beta.Beta.test_disk tests.test_beta.Beta.test_move tests.test_policies.Policies.test_recovery_page tests.test_review.Review.test_capability_errors
python -m tests.recovery_restart
```

For one witness use the full test name from results.txt without the trailing ok. For example

```sh
python -m django test --settings=experiments.provider_lab.settings --parallel=1 experiments.provider_lab.cases.Witnesses.test_native_receipt
```

Each clean run produced 33 passing case IDs. SHA-256 of sorted IDs and outcomes is `83f67d34e76a260ee2fb242d4101c782954464e69bc1d137269309de2bbba27f`. It excludes runner metadata and measures neither execution speed nor equivalence of real providers. Separately 29 existing cases and the four-phase SQLite restart drill passed. The profile suite replays from scratch. The existing drill uses persistent temporary state across processes.

## Evidence matrix

All rows ran contract, faults and recovery in cases.py. Adapter names refer to actual code in storeroom/versions.py. The optional module imports for name cleanup and the Azure exception are replaced locally. No SDK behavior was observed. The mappings follow docs/beta.md where listed. RustFS uses a hypothetical limited adapter here, independent of the provisioned environment described in docs/transfers.md.

| Label | Executed storage and adapter | Expected after overwrite | Conditional comparison | Other evidence |
|---|---|---|---|---|
| S3 | Memory and S3 | original pin | model only | synthetic native manifest, signing inputs, range, retention, direct adoption |
| R2 | Memory, ordinary Django | digest refusal | model only | no configured pin or native capability |
| Azure Blob | Memory and Azure | original pin | model only | injected stream version contradiction |
| GCS | Memory and GCS | original generation | model only | injected generation contradiction and worker |
| MinIO | Memory and Compatible | original pin | model only | S3 subset, no native or retention declaration |
| RustFS | Memory and Compatible | original pin | model only | same limited contract, no deployment assumptions |
| Local | Django FileSystemStorage in temporary directory | digest refusal | untested | actual collision with deterministic suffix |
| Generic Django | Memory subclass of Storage | digest refusal | untested | no provider extensions |

The six conditional labels share one independent model. Zero means absent, positive means match current generation. Its stale checks and deliberately broken writer test the oracle. No generic conditional guarantee follows from save. The S3 signing capture checks actual library arguments only. It binds length and omits create-only and comparison fields. Metadata assertions cover SQL author, filename, content type, size and digest. The native fake also records ContentType. Object tags, SDK metadata propagation, provider encryption and policy enforcement remain untested.

The common fault path distinguishes a one-byte interrupted write from a complete write with lost acknowledgement. Transport failure blocks publication until retry. The combined path replays one SQL part, forces a returned alternate key and failed SQL placement, repairs the pending locator, rolls back a later hold, rejects changed evidence and reinstates the hold. It then loses a restore commit reply, blocks collection and repair on transport error, preserves parts with a missing primary, repairs from backup, collects safely and retries the restore after promotion. Changed author conflicts. The ordinary controls check tenant separation, event count and content. The new hold gate is exercised inside a settings override with quiesced data. Follow docs/recovery.md for actual incident handling.

## Reuse and review boundaries

Add a synthetic label in model.PROFILES and implement only its exercised calls in fake.Memory or Base.configure. Keep the aliases private and expected results independent from returned capabilities. Use the Profiles and Witnesses groups separately when testing proposed changes. A corrected behavior can intentionally fail a historical characterization. Record new evidence separately.

Do not infer physical durability, real conditional semantics, replica consistency, SDK support or legal compliance from any pass. The fakes store tiny objects, one native session and a single retention acknowledgement. They omit true locking, network transport, clock expiry, external inventory and backend naming rules. Defer those checks. No change to production code or prior lab evidence is needed to run this package.
