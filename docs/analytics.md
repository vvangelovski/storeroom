# Analytics API

Use `storeroom.analytics` with a trusted, stable local
[collection snapshot](collections.md). See the [complete example](query.md)
and [verification guide](query-guide.md).

## Plain Python

`manifest(view)` verifies the snapshot and yields immutable `Entry` values
in pack and position order. Each row describes one logical item. The
Parquet representation uses these ordered columns.

| Column | DuckDB type | Meaning |
| --- | --- | --- |
| version | INTEGER | File schema number, omitted from Entry |
| source, period | VARCHAR each | Collection partition labels |
| item | VARCHAR | Unique logical ID |
| pack | BIGINT | Batch number starting at one |
| position | INTEGER | Item number starting at zero within a pack |
| size | BIGINT | Payload length in bytes |
| digest | VARCHAR | Lowercase SHA-256 of the payload |
| byte_start | BIGINT | Byte offset in the pack |

## Optional analytics extra

* `export(view)` returns immutable Parquet bytes and a [ContentId](core.md)
  receipt. Writers emit version 2 with all fields present. Version 1
  omits the final column and reads as `byte_start=None`. Readers check
  column order, names, types and all rows before filtering. Empty files
  with a supported schema yield zero rows. Unknown shapes and mixed
  versions fail. Re-export a checked collection to upgrade.
* `scan(data, receipt, *, partition=None, minimum=0)` yields entries in
  manifest order. Pass a Partition for exact equality and an inclusive
  minimum byte count from zero through 4 MiB. Both conditions must match.
* `statistics(data, receipt)` yields one Statistics per partition sorted
  by source and period, with partition, count, total, smallest and largest.
  Sizes measure uncompressed payload bytes.
* `verify(view, data, receipt)` returns the number of matching rows after
  checking the collection and comparing all represented fields. A different
  collection with identical entries can match. Keep the trusted checkpoint
  separately to identify the original. Expect Unverified on byte or row
  mismatches, ValueError on invalid shapes, limits or differing row counts,
  and possible native errors on malformed files.

## Boundaries

Use only trusted exports with independently retained receipts. Native
Parquet parsing is not a sandbox. Keep index files private because they
reveal labels, sizes and digests. Callers supply bytes, never SQL or paths.
Each operation uses a private file under /tmp, a single DuckDB thread,
disabled extension autoload and installation, and external access disabled
except for that file. Exhaust generators or close them to release resources.

The limits are 16,384 entries and 8 MiB of Parquet. Export inserts 128
rows at a time into an in-memory table. Validation tracks unique IDs and
queries can sort all rows. DuckDB has a 64 MB memory setting and disk
spill disabled. This setting does not cap total process memory, Python
objects or all native allocations. Use a single local writer and keep
the source stable throughout verification and export.
