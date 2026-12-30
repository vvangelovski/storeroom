"""Median regression gate with three scaled median absolute deviations."""

import json
import sys
from collections import defaultdict
from statistics import median


def samples(path):
    groups = defaultdict(list)
    with open(path) as stream:
        for line in stream:
            row = json.loads(line)
            if row["i"]:
                groups[row["op"]].append(row["ms"])
    return groups


def gate(old, new):
    for name, base in old.items():
        current = new[name]
        if min(len(current), len(base)) < 5:
            raise ValueError("Insufficient samples")
        center = median(base)
        limit = center + max(center * 0.2, 4.45 * median(abs(v - center) for v in base))
        print(name, center, median(current), limit)
        if median(current) > limit:
            raise SystemExit("Regression: repeat on isolated runner")


if __name__ == "__main__":
    gate(*map(samples, sys.argv[1:]))
