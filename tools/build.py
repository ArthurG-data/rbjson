"""Write the release assets to dist/: AllSets.json, AllCards.json, AllPrintings.json, AllProducts.json, Uuids.json
and AllUuids.json, the release schema of each file that has one (AllSets.schema.json, ..., AllUuids.schema.json), the
copies of the two schemas the record files extend (dataset_release.schema.json, dataset_uuids.schema.json), a gzip
copy of each, and SHA256SUMS. Refuses to build invalid data, data whose UUIDs are not the ones data/uuids.json gives
(run tools/uuids.py), a record file its release schema refuses (tools/release_schema.py), or a Uuids.json that
does not describe the records (tools/uuids_file.py).

    uv run python tools/build.py --version 0.7.0 [--date 2026-11-27]

Uuids.json is the UUID registry in the shape the four datasets share. AllUuids.json is the registry as rbjson
published it before: a reader that stored an id rbjson no longer uses (a printing renumbered or moved to another set)
finds the record's UUID in its bridges. It keeps its shape until the readers have moved.

meta.date is the date of the data, not of the build: by default the UTC day of the last commit that changed sets/ or
data/, so building one commit twice, on any day, writes the same bytes and the same SHA256SUMS. That needs the whole
git history. --date sets it instead.
"""
from __future__ import annotations

import argparse
import datetime
import gzip
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import legality
import rbjson
import release_schema
import uuids
import uuids_file

DIST = rbjson.ROOT / "dist"
DATA_PATHS = ("sets", "data", "legality", "mappings")


class Invalid(Exception):
    """The data, a release file or the date cannot be built; the message lists every problem."""


def outputs(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict], registry: dict, meta: dict,
            rules: dict[str, dict] | None = None, translations: dict | None = None,
            legality_data: tuple[dict, dict] | None = None) -> dict[str, dict]:
    """{file name: document} for the record files, AllOracles.json, Legality.json, AllRules.json (when rules are
    given), AllTranslations.json (when translations are given), Uuids.json and AllUuids.json, and the schemas of the
    files that have one. ``meta`` is {"version", "date"}. Raises Invalid, listing every problem, when the data, its
    UUIDs, legality, rules, translations or a release file are invalid, so that a build writes every file or none."""
    if legality_data is None:
        legality_data = legality.load()
    if legality_data is None:
        raise Invalid("legality/formats.json or legality/events.json missing")
    formats_doc, events_doc = legality_data

    errors = rbjson.validate(sets, files, sealed) or uuids.errors(files, sealed, registry, sets)
    if not errors:
        errors = legality.validate(sets, files, formats_doc, events_doc, as_of=meta["date"])
    flat = rbjson.flatten(sets, files, sealed, legality_data=legality_data, as_of=meta["date"])
    docs = release_schema.documents(flat, meta)
    if not errors:
        errors = release_schema.errors(docs)
    registry_doc = uuids_file.document(flat, registry, meta)
    if not errors:
        errors = uuids_file.errors(registry_doc, flat)
    oracles_doc = {"meta": meta, "data": flat["oracles"]}
    if not errors:
        errors = release_schema.oracles_errors(oracles_doc, registry_doc)
    legality_doc = {"meta": meta, "data": legality.document(sets, files, formats_doc, events_doc, meta["date"])}
    if not errors:
        errors = release_schema.legality_errors(legality_doc)
    rules_doc: dict | None = None
    if rules is not None:
        rules_doc = {"meta": meta, "data": rules}
        if not errors:
            errors = rbjson.validate_rules(rules, flat["cards"], sets) or release_schema.rules_errors(rules_doc)
    translations_doc: dict | None = None
    if translations is not None:
        translations_doc = {"meta": meta, "data": translations}
        if not errors:
            errors = (rbjson.validate_translations(translations, flat["cards"], sets)
                      or release_schema.translations_errors(translations_doc))
    if errors:
        raise Invalid("\n".join(errors))
    docs["AllOracles.json"] = oracles_doc
    docs["Legality.json"] = legality_doc
    docs["Uuids.json"] = registry_doc
    docs["AllUuids.json"] = {"meta": meta, "data": {k: {"keys": registry[k]["keys"], "bridges": registry[k]["bridges"]}
                                                    for k in release_schema.LEGACY_KINDS}}
    schemas = release_schema.schemas() | {
        "AllOracles.schema.json": release_schema.oracles_schema(),
        "Legality.schema.json": release_schema.legality_schema(),
        "AllUuids.schema.json": release_schema.uuids_schema(),
    }
    if rules_doc is not None:
        docs["AllRules.json"] = rules_doc
        schemas["AllRules.schema.json"] = release_schema.rules_schema()
    if translations_doc is not None:
        docs["AllTranslations.json"] = translations_doc
        schemas["AllTranslations.schema.json"] = release_schema.translations_schema()
    return docs | schemas


def assets(docs: dict[str, dict]) -> dict[str, bytes]:
    """{asset name: bytes} for every file a release attaches: each document of outputs(), the shared schemas as
    schema/release/ has them, a gzip copy of each, and SHA256SUMS, one line per other asset. The gzip copies hold
    no time or file name, so the same documents always give the same bytes."""
    out = {name: (json.dumps(doc, ensure_ascii=False, indent=2) + "\n" if name.endswith(".schema.json")
                  else json.dumps(doc, ensure_ascii=False, sort_keys=True)).encode("utf-8")
           for name, doc in docs.items()}
    out |= {name: (release_schema.SHARED / name).read_bytes() for name in release_schema.SHARED_FILES}
    out |= {f"{name}.gz": gzip.compress(data, mtime=0) for name, data in out.items()}
    out["SHA256SUMS"] = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n"
                                for name, data in sorted(out.items())).encode("utf-8")
    return out


def write(files: dict[str, bytes], dist: Path | None = None) -> None:
    dist = dist or DIST
    dist.mkdir(exist_ok=True)
    for name, data in files.items():
        (dist / name).write_bytes(data)


def data_date(root: Path = rbjson.ROOT) -> str:
    """meta.date: the UTC day of the last commit that changed sets/, data/ or legality/. Refuses a shallow clone,
    where the oldest commit fetched looks as if it added every file."""
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    if git("rev-parse", "--is-shallow-repository") == "true":
        raise Invalid("meta.date needs the whole git history, and this clone is shallow (git fetch --unshallow), "
                      "or pass --date")
    stamp = git("log", "-1", "--format=%ct", "--", *DATA_PATHS)
    if not stamp:
        raise Invalid("meta.date: no commit changed sets/ or data/ (or legality/)")
    return datetime.datetime.fromtimestamp(int(stamp), datetime.UTC).date().isoformat()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default="0.0.0-dev")
    ap.add_argument("--date", type=datetime.date.fromisoformat,
                    help="meta.date; default: the UTC day sets/, data/ or legality/ last changed")
    args = ap.parse_args()
    try:
        meta = {"version": args.version, "date": args.date.isoformat() if args.date else data_date()}
        docs = outputs(rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed(), uuids.load(), meta,
                       rules=rbjson.load_rules(), translations=rbjson.load_translations(),
                       legality_data=legality.load())
    except (Invalid, subprocess.CalledProcessError, OSError) as e:
        sys.exit(f"refusing to build:\n{e}")
    files = assets(docs)
    write(files)
    n = {name: len(docs[name]["data"]) for name in release_schema.RECORD_FILES}
    extras = "".join(f", {name}" for name in ("AllOracles.json", "Legality.json", "AllRules.json", "AllTranslations.json")
                     if name in docs)
    print(f"dist/ written, {len(files)} files dated {meta['date']}: {n['AllSets.json']} sets, "
          f"{len(docs['AllOracles.json']['data'])} oracles, {n['AllCards.json']} cards, "
          f"{n['AllPrintings.json']} printings, {n['AllProducts.json']} sealed products{extras}, Uuids.json, AllUuids.json, "
          "the schemas, their gzip copies and SHA256SUMS")


if __name__ == "__main__":
    main()
