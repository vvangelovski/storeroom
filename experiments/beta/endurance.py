"""Prepare only. Manual use after competing workloads finish."""

import resource
import sys
import time
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from .drill import configure


def check(actual, expected, size, parts):
    if actual != expected or parts or size > 128 << 20:
        raise RuntimeError("Storage drift or bound exceeded")


def main():
    if sys.argv[1:] != ["--after-fuzzweave", "--allow-24h"]:
        raise SystemExit("Requires both explicit confirmations")
    resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20))
    resource.setrlimit(resource.RLIMIT_CPU, (1800, 1800))
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        configure(root)
        from storeroom import documents as d
        from storeroom import maintenance
        from storeroom import multipart as mp
        from storeroom.models import Part

        start = time.monotonic()
        data = b"x" * 4096
        digest = sha256(data).hexdigest()

        def allow(*args):
            return True

        for n in range(1440):
            if time.monotonic() - start >= 86400:
                break
            row = d.reserve(
                tenant="trial",
                key="series",
                expected=n,
                request=str(n),
                digest=digest,
                size=len(data),
            )
            mp.put("trial", row.pk, 0, data, digest=digest, authorize=allow)
            mp.assemble("trial", row.pk, authorize=allow)
            d.finalize("trial", row.pk, authorize=allow)
            maintenance.collect("trial", row.pk, age=timedelta(), apply=True)
            files = list((root / "objects").rglob("*"))
            size = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
            check(sum(p.is_file() for p in files), n + 1, size, Part.objects.count())
            print(
                n, size, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, flush=True
            )
            time.sleep(max(0, start + 60 * (n + 1) - time.monotonic()))


if __name__ == "__main__":
    main()
