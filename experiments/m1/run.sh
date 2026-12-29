#!/bin/sh
set -eu
cd "$(dirname "$0")"
export RUSTFS_ACCESS_KEY=storeroomtrial
RUSTFS_SECRET_KEY=$(python -c 'import secrets;print(secrets.token_hex(24))')
export RUSTFS_SECRET_KEY
id=$(podman run --rm -d -p 127.0.0.1::9000 -e RUSTFS_ACCESS_KEY -e RUSTFS_SECRET_KEY docker.io/rustfs/rustfs@sha256:502109e401e377cb4bfb3fd3e2980aebaadbe21fd9db859deb967030107e6af7)
trap 'podman stop "$id" >/dev/null' EXIT
export PORT=$(podman port "$id" 9000/tcp | cut -d: -f2)
python compare.py disk
python compare.py s3
