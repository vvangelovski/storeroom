# Fault drill API

Import `run_drill`, `DrillReport` and `DrillFailure` from
`storeroom.core.faults`. See the [complete example](drill.md).

`run_drill(cycles=3) -> DrillReport` accepts a plain integer from 1 to 12.
Other values raise `ValueError` before setup. There is no target path.
Each invocation uses a fresh temporary local repository and waits up to
ten seconds for one child interpreter. Run serially on trusted local disk.

The fixed sequence checks a one-byte short write, a simulated reply
timeout after commit, a partial write raising ENOSPC, a broken SQLite
header and backup recovery, an abrupt child exit before metadata insertion,
then an immediate lock conflict and a stale update from another handle.
Two connections overlap in one worker. No network, physical disk
exhaustion, simultaneous worker race or power loss is exercised.

Each extra cycle reopens, publishes, retries once after a simulated lost
reply and checks the entire rainfall history. The final check runs SQLite
integrity validation, compares referenced files with the directory and
checks the expected bytes through verified repository reads.

The frozen result contains the ordered checkpoint strings in `events`,
the verified count in `revisions` (three plus cycles), and the number
and total size of unreferenced revision files in `orphan_files` and
`orphan_bytes`. Counts describe the fixture before temporary cleanup.

A missed checkpoint or unexpected inventory raises `DrillFailure`.
Storage, child timeout and content verification exceptions can propagate.
No partial report means recovery remains unconfirmed. Follow the
[operator checklist](drill-guide.md).
