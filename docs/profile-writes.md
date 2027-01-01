# Measure a local upload

Want to know how much memory a small verification uses? In about two
minutes you can trace a write, retry it and check what survived a database
reconnect. This diagnostic and the allocation changes are checkout-only.
The published 0.1.0b2 package does not include them.

## Run one trial

Start in this checkout's top directory with Python 3.12 or newer, SQLite,
Django 5.2 or 6.x already installed and a writable private temporary
directory with at least 100 MiB free. Use a fresh shell with no project
settings loaded. You don't need a server or cloud account.

```sh
python -m django --version
python -m ci.write_profile
```

Look for 43 JSON lines and a successful exit. The first line says
`sqlite` and `busy`. A second connection deliberately holds a write lock.
The reservation must fail without leaving a document. The last line says
`directory` and `retry`. Each case checks one revision and exact bytes
after reconnecting. Temporary data is removed on normal exit. Run the
same command again for a fresh store.

## Read the numbers

Find `tiny` with stage `verify`. Divide `peak` by 1024 for KiB of traced
Python allocations during that stage. Try a target below 64 KiB for
64 bytes of input. For `large` (1 MiB) use 512 KiB. For `assemble` try
6 MiB with both SQL and private directory staging. Each stores the 64-byte
tail first, then a 4 MiB part and an identical retry. The assembly figure
includes writing to final storage. Other part sizes and backends can differ.

Divide `ns` by one million for elapsed milliseconds. On `finalize` and
its five retries, `verify_ns` is the portion spent checking stored bytes.
Zero elsewhere means no nested timer. The separate verification warms
the file before publication. Fixture construction, database setup and
reconnect checks are outside the timers. Tracing adds overhead and
excludes native SQLite allocations, disk space and OS caches. Compare
multiple alternating runs on an idle machine before drawing conclusions.
Keep verification enabled even if it dominates.

## If something goes wrong

- Missing Django or missing module? Check the active environment and run
  from the checkout root. For a stdlib-only exercise, try
  [measuring a local history](measure-history.md).
- A traceback or incomplete output means the trial failed. Check temporary
  space and permissions, then retry in a fresh process. A repeated mismatch
  needs investigation before trusting the measurements.
- A high peak or slow retry is a diagnostic signal. Save the output and
  interpreter versions. Check CPU limits and storage load before comparing
  machines. These targets are local observations, never service guarantees.
