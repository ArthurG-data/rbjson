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

import changelog
import legality
import package
import rbjson
import release_schema
import sources
import uuids
import uuids_file

DIST = rbjson.ROOT / "dist"
DATA_PATHS = ("sets", "data", "legality", "mappings", "sources.json")


class Invalid(Exception):
    """The data, a release file or the date cannot be built; the message lists every problem."""


def outputs(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict], registry: dict, meta: dict,
            rules: dict[str, dict] | None = None, translations: dict | None = None,
            legality_data: tuple[dict, dict] | None = None,
            sources_doc: dict | None = None,
            changes: dict | None = None) -> dict[str, dict]:
    """{file name: document} for the record files, AllOracles.json, Legality.json, AllRules.json (when rules are
    given), AllTranslations.json (when translations are given), Changes.json (when changes are given), Uuids.json and
    AllUuids.json, and the schemas of the files that have one. ``meta`` is {"version", "date"}. Raises Invalid, listing
    every problem, when the data, its UUIDs, legality, rules, translations, sources or a release file are invalid, so
    that a build writes every file or none."""
    if legality_data is None:
        legality_data = legality.load()
    if legality_data is None:
        raise Invalid("legality/formats.json or legality/events.json missing")
    formats_doc, events_doc = legality_data

    base_meta = {"version": meta["version"], "date": meta["date"]}
    rich_meta = {**base_meta, "sources": sources.meta_summary(sources_doc)} if sources_doc is not None else dict(meta)

    errors = rbjson.validate(sets, files, sealed) or uuids.errors(files, sealed, registry, sets)
    if not errors and sources_doc is not None:
        errors = sources.validate(sources_doc, sets, files, sealed, rules)
    if not errors:
        errors = legality.validate(sets, files, formats_doc, events_doc, as_of=meta["date"])
    flat = rbjson.flatten(sets, files, sealed, legality_data=legality_data, as_of=meta["date"])
    docs = release_schema.documents(flat, rich_meta)
    if not errors:
        errors = release_schema.errors(docs)
    registry_doc = uuids_file.document(flat, registry, rich_meta)
    if not errors:
        errors = uuids_file.errors(registry_doc, flat)
    oracles_doc = {"meta": rich_meta, "data": flat["oracles"]}
    if not errors:
        errors = release_schema.oracles_errors(oracles_doc, registry_doc)
    legality_doc = {"meta": rich_meta, "data": legality.document(sets, files, formats_doc, events_doc, meta["date"])}
    if not errors:
        errors = release_schema.legality_errors(legality_doc)
    rules_doc: dict | None = None
    if rules is not None:
        rules_doc = {"meta": rich_meta, "data": rules}
        if not errors:
            errors = rbjson.validate_rules(rules, flat["cards"], sets) or release_schema.rules_errors(rules_doc)
    translations_doc: dict | None = None
    if translations is not None:
        translations_doc = {"meta": rich_meta, "data": translations}
        if not errors:
            errors = (rbjson.validate_translations(translations, flat["cards"], sets)
                      or release_schema.translations_errors(translations_doc))
    changes_doc: dict | None = None
    if changes is not None:
        changes_doc = {"meta": rich_meta, "data": changes}
        if not errors:
            errors = release_schema.changes_errors(changes_doc)
    if errors:
        raise Invalid("\n".join(errors))
    docs["AllOracles.json"] = oracles_doc
    docs["Legality.json"] = legality_doc
    docs["Uuids.json"] = registry_doc
    # AllUuids.json keeps its legacy closed meta ({version, date}) for backwards compatibility.
    docs["AllUuids.json"] = {"meta": base_meta, "data": {k: {"keys": registry[k]["keys"], "bridges": registry[k]["bridges"]}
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
    if changes_doc is not None:
        docs["Changes.json"] = changes_doc
        schemas["Changes.schema.json"] = release_schema.changes_schema()
    return docs | schemas


def assets(docs: dict[str, dict], *, include_sqlite: bool = True) -> dict[str, bytes]:
    """{asset name: bytes} for every file a release attaches: each document of outputs(), the shared schemas as
    schema/release/ has them, a gzip copy of each, rbjson.sqlite.gz (when include_sqlite is True), CHANGES.md (when
    Changes.json is present), and SHA256SUMS, one line per other asset. The gzip copies hold no time or file name,
    so the same documents always give the same bytes."""
    out = {name: (json.dumps(doc, ensure_ascii=False, indent=2) + "\n" if name.endswith(".schema.json")
                  else json.dumps(doc, ensure_ascii=False, sort_keys=True)).encode("utf-8")
           for name, doc in docs.items()}
    out |= {name: (release_schema.SHARED / name).read_bytes() for name in release_schema.SHARED_FILES}
    out |= {f"{name}.gz": gzip.compress(data, mtime=0) for name, data in out.items()}
    if include_sqlite:
        out["rbjson.sqlite.gz"] = package.build_sqlite_gz(docs)
    if "Changes.json" in docs:
        cdoc = docs["Changes.json"]
        out["CHANGES.md"] = changelog.render_markdown(
            cdoc["data"], version=cdoc["meta"]["version"], date=cdoc["meta"]["date"]
        ).encode("utf-8")
    out["SHA256SUMS"] = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n"
                                for name, data in sorted(out.items())).encode("utf-8")
    return out


def write(files: dict[str, bytes], dist: Path | None = None) -> None:
    dist = dist or DIST
    dist.mkdir(exist_ok=True)
    for name, data in files.items():
        (dist / name).write_bytes(data)


def data_date(root: Path = rbjson.ROOT) -> str:
    """meta.date: the UTC day of the last commit that changed sets/, data/, legality/, mappings/, or sources.json.
    Refuses a shallow clone, where the oldest commit fetched looks as if it added every file."""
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
    ap.add_argument("--since", metavar="REF",
                    help="baseline git ref for Changes.json & CHANGES.md (default: latest v* tag)")
    ap.add_argument("--no-changes", action="store_true", help="skip generating Changes.json and CHANGES.md")
    ap.add_argument("--no-sqlite", action="store_true", help="skip building rbjson.sqlite.gz")
    args = ap.parse_args()
    try:
        meta = {"version": args.version, "date": args.date.isoformat() if args.date else data_date()}
        sets = rbjson.load_sets()
        files_data = rbjson.load_cards()
        sealed = rbjson.load_sealed()
        rules = rbjson.load_rules()
        translations = rbjson.load_translations()
        legality_data = legality.load()
        sources_doc = sources.load()
        changes_data: dict | None = None
        if not args.no_changes:
            base_ref = args.since or changelog.latest_release_tag(exclude=f"v{args.version}")
            if base_ref:
                before = changelog.load_snapshot_at(base_ref)
                after = changelog.load_current(sets, files_data, sealed, legality_data, rules)
                changes_data = changelog.diff_snapshots(before, after, baseline_ref=base_ref)
        docs = outputs(sets, files_data, sealed, uuids.load(), meta,
                       rules=rules, translations=translations,
                       legality_data=legality_data, sources_doc=sources_doc,
                       changes=changes_data)
    except (Invalid, subprocess.CalledProcessError, OSError, ValueError) as e:
        sys.exit(f"refusing to build:\n{e}")
    files = assets(docs, include_sqlite=not args.no_sqlite)
    write(files)
    n = {name: len(docs[name]["data"]) for name in release_schema.RECORD_FILES}
    extras = "".join(f", {name}" for name in ("AllOracles.json", "Legality.json", "AllRules.json",
                                              "AllTranslations.json", "Changes.json")
                     if name in docs)
    sqlite_note = ", rbjson.sqlite.gz" if "rbjson.sqlite.gz" in files else ""
    print(f"dist/ written, {len(files)} files dated {meta['date']}: {n['AllSets.json']} sets, "
          f"{len(docs['AllOracles.json']['data'])} oracles, {n['AllCards.json']} cards, "
          f"{n['AllPrintings.json']} printings, {n['AllProducts.json']} sealed products{extras}{sqlite_note}, "
          "Uuids.json, AllUuids.json, the schemas, their gzip copies and SHA256SUMS")


if __name__ == "__main__":
    main()
