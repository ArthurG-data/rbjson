# Handoff to AutoMana: rbjson's Uuids.json, set UUIDs and release files (contract version 2)

For the session working in the AutoMana repository. It covers rbjson issues 18 (`Uuids.json`, contract version 1) and
20 (release files, wrapper and record ids, contract version 2). AutoMana has nothing to change first: every change is a
new file or a new field. It reads `AllUuids.json` as it did, and that file does not change.

Every AutoMana path and line below is on `origin/dev` at commit `d48d933ba`. Read it with `git show origin/dev:<path>`;
a line number may have moved.

## Which release carries it

The next `v*` tag on `main` (0.7.0 if nothing else is tagged first). rbjson releases only on a tag, or on a release
published from the GitHub web UI, so merging the pull request releases nothing. The latest release today is v0.6.0.
CI's `release` job builds `dist/` and attaches every file `dist/SHA256SUMS` lists, and `SHA256SUMS` itself.

## What changes in the release

New files:

- `Uuids.json`, the registry in the shape the four datasets share: `{"meta": {"version", "date", "uuidsVersion": 1},
  "data": {kind: {uuid: entry}}}` for the kinds `printings`, `oracles`, `sets`, `products` and rbjson's own `cards`. A
  live entry has `id` (the record's key), a printing also `oracleId`, and optional `aliases`. A UUID no record holds is
  `{"status": "retired", "successors": [...]}` and keeps `id` and `oracleId` when known. `successors` are recorded in
  rbjson's `data/uuids.json`. The 12 `OPP-*` cards whose printings moved to another card are the only retired UUIDs
  today, each with the card that took its printings as successor.
- `AllSets.schema.json`, `AllCards.schema.json`, `AllPrintings.schema.json`, `AllProducts.schema.json` (already attached,
  now extending the shared schema), `dataset_release.schema.json` and `dataset_uuids.schema.json` (copies of
  AutoMana's `docs/architecture/` files, byte for byte), a `.gz` of every JSON file, and `SHA256SUMS`.

New fields:

- Every set in `AllSets.json` has `id` and `uuid`. The registry has a new `sets` kind (`uuid5(NAMESPACE, "sets:<code>")`).
- Every card in `AllCards.json` has `id`, equal to its number and its key.
- Every printing in `AllPrintings.json` has `oracleId`, its card's.
- `meta.contractVersion` is `2` in the four record files. `meta.date` is the UTC day of the last commit that changed
  `sets/` or `data/`.

Unchanged: `AllUuids.json` keeps its shape. Its `meta` is `{version, date}`, its `data` holds exactly `cards`,
`printings`, `products` and `oracles`, each with `keys` and `bridges` only, and `AllUuids.schema.json` is byte for byte
v0.6.0's. Nothing in it mentions sets or successors. rbjson will keep it until AutoMana reads `Uuids.json` (AutoMana
issue 3692).

## What AutoMana reads, and what moves

- `src/automana/core/services/riftbound_catalog/rbjson_build.py:232` calls `set_uuid_rows("rbjson", ...)`
  (`src/automana/core/services/app_integration/shared/dataset_uuids.py:102`), which skips a set with no `uuid` and counts
  it as `missing`. From the release on, every set has one, so the loader writes an `rbjson_set_uuid` row per set where it
  skipped nine. Check that the `uuid_skipped` counts the load reports drop to zero for sets, and that no other set
  shares a UUID (rbjson checks that too).
- The rekey step reads `AllUuids.json` through `_registry_uuid` and `_resolve_uuid`
  (`src/automana/core/services/riftbound_catalog/rbjson_rekey.py:41` and `:50`), looking up `id:<rbjson id>` in `keys`
  then `bridges`. Both are as they were, and the file is the same bytes as v0.6.0's apart from what the data itself
  changed.
- `rbjson_release.py:17` and `:20` list the four record stems and `AllUuids`. `release_files.py:86` checks `meta` for a
  `version` and nothing else, so `contractVersion` passes. The extra assets (`.gz`, schemas, `Uuids.json`,
  `SHA256SUMS`) are files the loader never asks for.
- A printing's `oracleId` and a card's `id` are new fields on records AutoMana parses without a strict schema.

## Order

None is needed. AutoMana can deploy before or after the release. Reading `Uuids.json` itself (printing, oracle, set and
product lookups, and retired UUIDs with their successors) is AutoMana issue 3692, and waits for this release only to
have a file to read. Until then the nightly load reads the same four files and `AllUuids.json` as before.

What no one waits for: the set UUID rows are the only change a load makes on its own.
