#!/bin/sh
set -eu
engine=${STOREROOM_ENGINE:-podman}
export POSTGRES_PASSWORD="$(openssl rand -hex 24)" RUSTFS_ACCESS_KEY=storeroomtrial RUSTFS_SECRET_KEY="$(openssl rand -hex 24)"
pg=$("$engine" run --rm -d -p 127.0.0.1::5432 -e POSTGRES_PASSWORD docker.io/library/postgres:16-alpine)
s3=""
cleanup() {
  "$engine" stop "$pg" >/dev/null
  if [ -n "$s3" ]; then "$engine" stop "$s3" >/dev/null; fi
}
trap cleanup EXIT
export STOREROOM_PG=$("$engine" port "$pg" 5432/tcp | cut -d: -f2)
i=0
until "$engine" exec "$pg" pg_isready -h 127.0.0.1 -U postgres; do
  i=$((i+1))
  [ "$i" -lt 60 ] || exit 1
  sleep 1
done
python -m django test tests --settings=tests.settings
python -m experiments.m70.postgres
if [ -n "${STOREROOM_BUDGET_BASE:-}" ]; then
  sample=$(mktemp)
  DJANGO_SETTINGS_MODULE=tests.settings PROFILE_DISK=1 python -m experiments.beta.profile > "$sample"
  python -m experiments.beta.budget "$STOREROOM_BUDGET_BASE" "$sample"
fi
case "$(uname -m)" in
  arm64|aarch64) digest=502109e401e377cb4bfb3fd3e2980aebaadbe21fd9db859deb967030107e6af7 ;;
  x86_64|amd64) digest=731e5da6197ab36a70be97a3fc094e9b56958c2f6ec2c1386189c5817f28b249 ;;
  *) exit 1 ;;
esac
s3=$("$engine" run --rm -d -p 127.0.0.1::9000 -e RUSTFS_ACCESS_KEY -e RUSTFS_SECRET_KEY docker.io/rustfs/rustfs@sha256:$digest)
export STOREROOM_S3=$("$engine" port "$s3" 9000/tcp|cut -d: -f2)
python - <<'PY'
import os,time,django
os.environ['DJANGO_SETTINGS_MODULE']='tests.settings'
django.setup()
from django.core.files.storage import default_storage as storage
from botocore.exceptions import EndpointConnectionError
client=storage.connection.meta.client
for attempt in range(40):
    try:
        client.list_buckets()
        break
    except EndpointConnectionError:
        time.sleep(.5)
client.create_bucket(Bucket=storage.bucket_name,ObjectLockEnabledForBucket=True)
client.put_bucket_versioning(Bucket=storage.bucket_name,VersioningConfiguration={"Status":"Enabled"})
PY
report=$(mktemp)
if ! python -m django test tests --settings=tests.settings -v 2 >"$report" 2>&1; then
  cat "$report"
  exit 1
fi
cat "$report"
for test_name in test_pin test_provider_session test_direct test_large_transfer test_retention; do
  grep -E "^$test_name .*tests.test_(transfer|native|lifecycle).*ok$" "$report" >/dev/null || exit 1
done
if grep -E "skipped .(RustFS|server|PostgreSQL)" "$report"; then exit 1; fi
