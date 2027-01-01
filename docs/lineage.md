# Lineage API

Use `storeroom.core.lineage` with plain Python and published [bundles](bundles.md).
For a complete working example see [Trace a rainfall report](trace.md).
Existing bundles need no changes.

## Record a run

* `Run(tenant, name, bundle, code, dependencies, seed, config, parents=())`
  is immutable. Use a unique logical name per run within the collection.
  Pass the snapshot manifest's receipt as `bundle` and a
  [ContentId](repository.md) of exact source bytes as `code`.
* Dependencies and configuration are tuples of unique string key and
  string value pairs. Record exact versions including the interpreter.
  Use empty tuples when appropriate. Keep secrets out of all metadata.
  Seed accepts integers from zero through 2⁶⁴ − 1 or `None` for no seed.
  Booleans are rejected. The caller applies settings and seeds.
* `run.pin` returns a `Pin(name, receipt)` over the encoded run. Supply a
  tuple of earlier pins as parents. Duplicate parent names and direct
  self references raise `Conflict`. Labels and pair elements are printable,
  nonblank strings of at most 128 characters. Names are case sensitive.
* `run.encode()` returns up to 1 MiB of ASCII JSON. `Run.decode(raw)`
  accepts only canonical bytes. Invalid encodings raise `ValueError`.
  Version one uses the array below. Each identity is a pair of byte
  count and lowercase SHA-256 hex digest. Pairs sort by key and parents
  by name in Unicode code point order. Strings use Python's default
  JSON escapes without Unicode normalization. No whitespace separates
  tokens. Bundle entry order remains significant.

```text
[1,tenant,name,bundle,code,dependencies,seed,config,[[parentName,size,digest],...]]
```

## Verify a collection

`Collection(tenant, records)` copies a trusted mapping from allowed names
to pairs of encoded bytes and published directory paths (`pathlib.Path`).
Use a separate collection per authorized reader and request. The application
authenticates readers, selects paths and enforces filesystem isolation.
Only include small private directories under your control. Files remain on
disk and are checked again on each trace. See [access and troubleshooting](trace-guide.md).

`collection.trace(root)` takes an independently trusted Pin. It checks
reachable names, tenant, cycles, every receipt and every published bundle.
It returns a tuple of runs with shared ancestors once, parents before
children and the requested run last. Unrelated records are ignored.
Missing or foreign runs raise `LookupError`, cycles raise `Conflict`,
receipt mismatches raise `Unverified` and storage errors can raise `OSError`.

`collection.check_replay(root, actual, output)` verifies the original trace,
compares a newly measured Run including its logical name and all metadata,
then verifies the separate published output directory. Success returns
`None`. A changed run raises `Unverified` and reuse of the original directory
raises `Conflict`. Matching bytes cannot establish who produced the data,
whether the recorded code ran or whether all dependencies were declared.
Keep trusted pins outside writable artifact storage.
