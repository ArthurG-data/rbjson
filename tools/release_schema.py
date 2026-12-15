"""The JSON schemas of the release files, dist/All*.json, built from the schemas of the files in data/.

The four record files, AllSets.json, AllCards.json, AllPrintings.json and AllProducts.json, are
``{"meta": {...}, "data": {id: record}}``. Each record extends a record of dataset_release.schema.json, the schema
AutoMana shares with the other datasets (contract version 2, docs/architecture/DATASET_UUID_CONTRACT.md in AutoMana).
schema/release/ holds unchanged copies of it and of dataset_uuids.schema.json, and a release ships both. A release
schema has no $id: a reader resolves its $ref by registering the two copies under their file names, as registry()
does.

The records are those of sets/ and data/ flattened (rbjson.flatten): a card carries its number as id and its set,
oracleId and the ids of its printings, and a printing carries its card number, set, language and the card's oracleId.
Building the schemas from schema/ keeps the two from drifting apart. Every field is declared, so a field flatten adds
without a schema stops the build. build.py checks each file against its schema and writes the schemas next to the
files, for a reader to check its download.

AllUuids.json, the registry as rbjson published it before Uuids.json, keeps the schema it had (uuids_schema()).
"""
from __future__ import annotations

import copy
import functools
import json

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

import rbjson

SHARED = rbjson.SCHEMAS / "release"
SHARED_FILES = ("dataset_release.schema.json", "dataset_uuids.schema.json")
# {record file: its key in rbjson.flatten}
RECORD_FILES = {"AllSets.json": "sets", "AllCards.json": "cards", "AllPrintings.json": "printings",
                "AllProducts.json": "products"}
UUID = {"type": "string", "format": "uuid"}
# The kinds of AllUuids.json, which stays as it was: keys and bridges of each, and nothing else.
LEGACY_KINDS = ("cards", "printings", "products", "oracles")
BASE = "https://github.com/ArthurG-data/rbjson/schema/release"
# Schema errors listed per file. A field gone wrong on every printing would otherwise list 2,000 lines.
MAX_ERRORS = 20


def _source(name: str) -> dict:
    return json.loads((rbjson.SCHEMAS / name).read_text(encoding="utf-8"))


def _record(shared: str, source: dict, required: list[str], **properties: dict) -> dict:
    """source, a record of a schema in schema/, with properties added, extending the shared record. It is closed
    with unevaluatedProperties rather than additionalProperties, which would refuse the fields the $ref brings."""
    record = copy.deepcopy(source)
    record.pop("additionalProperties", None)
    record["properties"].update(properties)
    record["required"] = list(dict.fromkeys([*record.get("required", []), *required]))
    return {"$ref": f"dataset_release.schema.json#/$defs/{shared}", **record, "unevaluatedProperties": False}


def _file(title: str, description: str, record: dict, defs: dict | None = None) -> dict:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": title,
        "description": description,
        "$ref": "dataset_release.schema.json#/$defs/file",
        "properties": {"data": {"additionalProperties": {"$ref": "#/$defs/record"}}},
        "$defs": {**(defs or {}), "record": record},
    }


def schemas() -> dict[str, dict]:
    """{schema file name: schema} for the four record files: AllSets.schema.json for AllSets.json, and so on."""
    sets = _source("sets.schema.json")["items"]
    cards = _source("cards.schema.json")
    card, defs = cards["properties"]["cards"]["items"], cards["$defs"]
    number = card["properties"]["number"]
    set_code = {"type": "string", "pattern": "^[A-Z]{2,3}$"}
    oracle = {**UUID, "description": "Shared by every card with this name and subtitle: a reprint has its own number "
                                     "and the same oracleId."}

    card_record = _record("cardRecord", card, ["id", "set", "uuid", "oracleId", "printings"],
                          id={**number, "description": "The card number, the card's key."}, set=set_code,
                          oracleId=oracle,
                          printings={"type": "array", "minItems": 1, "items": defs["printing"]["properties"]["id"]})
    printing = _record("printingRecord", defs["printing"],
                       ["number", "set", "language", "uuid", "oracleId", "finishesKnown"],
                       number=number, set=set_code, oracleId=oracle,
                       finishesKnown={"type": "boolean", "description": "Whether the printing's finishes are known: "
                                      "false means unknown (never priced by TCGplayer, or a non-English printing), never "
                                      "that it has no finish. True with finishesInferred when they were inferred."})
    product = _source("sealed.schema.json")["properties"]["products"]["items"]
    return {
        "AllSets.schema.json": _file(
            "rbjson AllSets.json", "Every set, keyed by set code.", _record("setRecord", sets, ["uuid"])),
        "AllCards.schema.json": _file(
            "rbjson AllCards.json", "Every card, keyed by card number: the facts its printings share.", card_record,
            {"byLanguage": defs["byLanguage"]}),
        "AllPrintings.schema.json": _file(
            "rbjson AllPrintings.json", "Every printing, keyed by printing id, with its card's number and oracleId.",
            printing),
        "AllProducts.schema.json": _file(
            "rbjson AllProducts.json", "Every sealed product, keyed by product id.",
            _record("productRecord", product, ["uuid"])),
    }


def uuids_schema() -> dict:
    """AllUuids.json, the registry as it was published before Uuids.json: ``{"meta": {"version", "date"}, "data":
    {kind: {"keys": {...}, "bridges": {...}}}}`` for the four LEGACY_KINDS, every value a UUID. It keeps its $id and
    its closed meta, so the file and its schema stay as readers know them."""
    part = {"type": "object", "additionalProperties": UUID}
    kind = {"type": "object", "additionalProperties": False, "required": ["keys", "bridges"],
            "properties": {"keys": part, "bridges": part}}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"{BASE}/AllUuids.schema.json",
        "title": "rbjson UUID registry",
        "type": "object",
        "additionalProperties": False,
        "required": ["meta", "data"],
        "properties": {
            "meta": {"type": "object", "additionalProperties": False, "required": ["version", "date"],
                     "properties": {"version": {"type": "string", "minLength": 1},
                                    "date": {"type": "string", "format": "date"}}},
            "data": {"type": "object", "additionalProperties": False, "required": list(LEGACY_KINDS),
                     "properties": {k: kind for k in LEGACY_KINDS}},
        },
    }


def _strip_meta(schema: dict) -> dict:
    return {k: v for k, v in schema.items() if k not in ("$schema", "$id")}


def _companion_meta() -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["version", "date"],
        "properties": {
            "version": {"type": "string", "minLength": 1},
            "date": {"type": "string", "format": "date"},
        },
    }


def rules_schema() -> dict:
    """Release schema for AllRules.json (official rules, symbols, keywords, errata, and Q&A rulings)."""
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "rbjson AllRules.json",
        "description": "Official Riot Riftbound rules documents, core rules constants, inline symbol legend, canonical keywords, dated card errata, and FAQ rulings.",
        "type": "object",
        "additionalProperties": False,
        "required": ["meta", "data"],
        "properties": {
            "meta": _companion_meta(),
            "data": {
                "type": "object",
                "additionalProperties": False,
                "required": ["rules", "errata", "rulings"],
                "properties": {
                    "rules": _strip_meta(_source("rules.schema.json")),
                    "errata": _strip_meta(_source("errata.schema.json")),
                    "rulings": _strip_meta(_source("rulings.schema.json")),
                },
            },
        },
    }


def translations_schema() -> dict:
    """Release schema for AllTranslations.json (localized vocabularies, set names, and per-oracleId card text)."""
    src = _source("translations.schema.json")
    defs = src.get("$defs", {})
    data_schema = {k: v for k, v in src.items() if k not in ("$schema", "$id", "$defs")}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "rbjson AllTranslations.json",
        "description": "Localized closed-vocabulary labels, per-set names, and per-oracleId card names, subtitles, rules text, Equipment effects, and tags across all printed languages.",
        "type": "object",
        "additionalProperties": False,
        "required": ["meta", "data"],
        "properties": {
            "meta": _companion_meta(),
            "data": data_schema,
        },
        "$defs": defs,
    }


@functools.cache
def registry() -> Registry:
    """The two shared schemas under their file names, which the release schemas' $ref name."""
    return Registry().with_resources(
        (name, Resource.from_contents(json.loads((SHARED / name).read_text(encoding="utf-8"))))
        for name in SHARED_FILES)


@functools.cache
def _validators() -> dict[str, Draft202012Validator]:
    return {name: Draft202012Validator(schemas()[name.replace(".json", ".schema.json")], registry=registry(),
                                       format_checker=FormatChecker())
            for name in RECORD_FILES}


def documents(flat: dict[str, dict], meta: dict) -> dict[str, dict]:
    """{record file name: {"meta": meta plus contractVersion, "data": records}}, from rbjson.flatten's output."""
    meta = {**meta, "contractVersion": 2}
    return {name: {"meta": meta, "data": flat[key]} for name, key in RECORD_FILES.items()}


def errors(docs: dict[str, dict]) -> list[str]:
    """A message for each record of the four record files in docs whose id is not its key, then for each place a
    file breaks its release schema, at most MAX_ERRORS a file. JSON Schema cannot compare an id with its key."""
    out = [f"{name}: {key}: " + (f"id is {record['id']}, not its key" if "id" in record else "has no id")
           for name in RECORD_FILES for key, record in docs[name]["data"].items() if record.get("id") != key]
    for name, validator in _validators().items():
        found = [f"{name}: {e.json_path}: {e.message}" for e in validator.iter_errors(docs[name])]
        out += found[:MAX_ERRORS]
        if len(found) > MAX_ERRORS:
            out.append(f"{name}: and {len(found) - MAX_ERRORS} more")
    return out


def rules_errors(doc: dict) -> list[str]:
    """Schema validation errors for AllRules.json, at most MAX_ERRORS."""
    validator = Draft202012Validator(rules_schema(), format_checker=FormatChecker())
    found = [f"AllRules.json: {e.json_path}: {e.message}" for e in validator.iter_errors(doc)]
    if len(found) > MAX_ERRORS:
        return [*found[:MAX_ERRORS], f"AllRules.json: and {len(found) - MAX_ERRORS} more"]
    return found


def translations_errors(doc: dict) -> list[str]:
    """Schema validation errors for AllTranslations.json, at most MAX_ERRORS."""
    validator = Draft202012Validator(translations_schema(), format_checker=FormatChecker())
    found = [f"AllTranslations.json: {e.json_path}: {e.message}" for e in validator.iter_errors(doc)]
    if len(found) > MAX_ERRORS:
        return [*found[:MAX_ERRORS], f"AllTranslations.json: and {len(found) - MAX_ERRORS} more"]
    return found
