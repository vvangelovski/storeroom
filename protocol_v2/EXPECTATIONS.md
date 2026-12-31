# Frozen before implementation • Storeroom M95 • v2 phase one

Only an exact first settlement proves historical publication. All named
vectors except absent have this proof, including foreign and gap.

| Case | Current |
| --- | --- |
| live | active |
| undone | reversed |
| removed | reversed |
| rollback | unknown |
| unavailable | unknown |
| missing | unknown |
| replaced | conflict |
| foreign | conflict |
| gap | conflict |
| absent | unknown |

A malformed order or conflicting identity must block even if the tip is
missing. A valid but shorter prefix cannot establish current visibility.
Compensation is terminal. Exact retries after reversal must leave the
history and bytes untouched. Two competing compensations must leave one
transition. Restored old bytes must never revive the effect. A restored
old history needs an independent tip, and a same-height fork requires a
trusted content commitment too. A stale active observation cannot safely
authorize later use. Demonstrate the gap and a fenced recheck.

Assume single-host cooperation, independently trusted fresh evidence,
tiny immutable bytes and correct authorization by the caller. Exercise
real core reads if available. A portable suite must also run without it.
The JSON observations alone never confer write authority.
