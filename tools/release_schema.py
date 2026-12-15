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
    legality_defs = _source("legality.schema.json")["$defs"]
    card, defs = cards["properties"]["cards"]["items"], cards["$defs"]
    number = card["properties"]["number"]
    set_code = {"type": "string", "pattern": "^[A-Z0-9]{2,6}$"}
    oracle = {**UUID, "description": "Shared by every card with this name and subtitle: a reprint has its own number "
                                     "and the same oracleId."}
    is_tl = {"type": "boolean",
             "description": "True when the record is a tournament-playable card from a released set as of meta.date "
                            "(false for tokens, oversized promos, and unreleased preview sets)."}
    legalities_ref = {"$ref": "#/$defs/legalitiesMap",
                      "description": "Scryfall-style format legality map evaluated as of meta.date."}
    leg_shared_defs = {
        "legalityStatus": legality_defs["legalityStatus"],
        "legalitiesMap": legality_defs["legalitiesMap"],
    }

    set_record = _record(
        "setRecord", sets, ["uuid", "cardCount", "printingCount", "languages"],
        cardCount={"type": "integer", "minimum": 0, "description": "Number of distinct cards filed under this set."},
        printingCount={"type": "integer", "minimum": 0, "description": "Total number of printings across all languages filed under this set."},
        languages={
            "type": "array",
            "uniqueItems": True,
            "items": {"enum": ["en", "fr", "de", "ja", "ko", "zh-cn"]},
            "description": "Languages with printings in this set (or declared releases for sealed_only sets).",
        },
    )
    card_record = _record("cardRecord", card,
                          ["id", "set", "uuid", "oracleId", "layout", "printings", "isTournamentLegal", "legalities"],
                          id={**number, "description": "The card number, the card's key."}, set=set_code,
                          oracleId=oracle,
                          printings={"type": "array", "minItems": 1, "items": defs["printing"]["properties"]["id"]},
                          isTournamentLegal=is_tl, legalities=legalities_ref)
    printing = _record("printingRecord", defs["printing"],
                       ["number", "set", "language", "uuid", "illustrationId", "oracleId",
                        "imageStatus", "finishesKnown",
                        "isOvernumbered", "isAlternateArt", "isSigned", "isFullArt", "isOversized",
                        "isTournamentLegal", "legalities"],
                       number=number, set=set_code, oracleId=oracle,
                       finishesKnown={"type": "boolean", "description": "Whether the printing's finishes are known: "
                                      "false means unknown (never priced by TCGplayer and not inferable), never "
                                      "that it has no finish. True with finishesInferred when they were inferred."},
                       isTournamentLegal=is_tl, legalities=legalities_ref)
    product = _source("sealed.schema.json")["properties"]["products"]["items"]
    return {
        "AllSets.schema.json": _file(
            "rbjson AllSets.json", "Every set, keyed by set code.", set_record),
        "AllCards.schema.json": _file(
            "rbjson AllCards.json", "Every card, keyed by card number: the facts its printings share.", card_record,
            {"byLanguage": defs["byLanguage"], "face": defs["face"], **leg_shared_defs}),
        "AllPrintings.schema.json": _file(
            "rbjson AllPrintings.json", "Every printing, keyed by printing id, with its card's number and oracleId.",
            printing, leg_shared_defs),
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
            "sources": {
                "type": "object",
                "minProperties": 1,
                "additionalProperties": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["url", "fetchedAt", "counts"],
                    "properties": {
                        "url": {"type": "string", "format": "uri"},
                        "fetchedAt": {"type": "string", "format": "date"},
                        "counts": {
                            "type": "object",
                            "additionalProperties": {"type": "integer", "minimum": 0},
                        },
                    },
                },
            },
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


def legality_schema() -> dict:
    """Release schema for Legality.json (format rules, active banlists, rotation schedule, and banlist history)."""
    src = _source("legality.schema.json")
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "rbjson Legality.json",
        "description": "Official Riftbound format definitions, active ban lists as of meta.date, 2028 rotation schedule, and full chronological banlist history.",
        "type": "object",
        "additionalProperties": False,
        "required": ["meta", "data"],
        "properties": {
            "meta": _companion_meta(),
            "data": {"$ref": "#/$defs/legalityData"},
        },
        "$defs": copy.deepcopy(src["$defs"]),
    }


def oracles_schema() -> dict:
    """Release schema for AllOracles.json (Scryfall oracle_cards equivalent keyed by oracleId)."""
    cards = _source("cards.schema.json")
    card_props = copy.deepcopy(cards["properties"]["cards"]["items"]["properties"])
    printing_id = copy.deepcopy(cards["$defs"]["printing"]["properties"]["id"])
    legality_defs = _source("legality.schema.json")["$defs"]
    gameplay_fields = (
        "name", "subtitle", "type", "superTypes", "domains", "energy", "power",
        "might", "mightBonus", "tags", "text", "effect", "keywords", "orientation",
        "layout", "faces",
    )
    oracle_props = {
        "oracleId": {**UUID, "description": "The oracle's UUID, matching its key in data."},
        **{k: card_props[k] for k in gameplay_fields},
        "isTournamentLegal": {
            "type": "boolean",
            "description": "True when the oracle is a tournament-playable card with at least one released set on or before meta.date.",
        },
        "legalities": {
            "$ref": "#/$defs/legalitiesMap",
            "description": "Scryfall-style format legality map evaluated as of meta.date.",
        },
        "firstReleasedAt": {
            "type": "string",
            "format": "date",
            "description": "Earliest releaseDate among sets containing this oracle, when known.",
        },
        "cardIds": {
            "type": "array",
            "minItems": 1,
            "uniqueItems": True,
            "items": copy.deepcopy(card_props["number"]),
            "description": "Sorted card numbers (AllCards.json keys) sharing this oracleId.",
        },
        "printingIds": {
            "type": "array",
            "minItems": 1,
            "uniqueItems": True,
            "items": printing_id,
            "description": "Sorted printing ids (AllPrintings.json keys) sharing this oracleId.",
        },
    }
    oracle_record = {
        "type": "object",
        "additionalProperties": False,
        "required": ["oracleId", "name", "isTournamentLegal", "legalities", "cardIds", "printingIds"],
        "properties": oracle_props,
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "rbjson AllOracles.json",
        "description": "Every Riftbound gameplay card (oracleId) with canonical gameplay facts, format legalities, first release date, and all card/printing ids.",
        "type": "object",
        "additionalProperties": False,
        "required": ["meta", "data"],
        "properties": {
            "meta": _companion_meta(),
            "data": {
                "type": "object",
                "propertyNames": copy.deepcopy(legality_defs["uuid"]),
                "additionalProperties": {"$ref": "#/$defs/oracle"},
            },
        },
        "$defs": {
            "face": copy.deepcopy(cards["$defs"]["face"]),
            "legalityStatus": copy.deepcopy(legality_defs["legalityStatus"]),
            "legalitiesMap": copy.deepcopy(legality_defs["legalitiesMap"]),
            "oracle": oracle_record,
        },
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


def legality_errors(doc: dict) -> list[str]:
    """Schema validation errors for Legality.json, at most MAX_ERRORS."""
    validator = Draft202012Validator(legality_schema(), format_checker=FormatChecker())
    found = [f"Legality.json: {e.json_path}: {e.message}" for e in validator.iter_errors(doc)]
    if len(found) > MAX_ERRORS:
        return [*found[:MAX_ERRORS], f"Legality.json: and {len(found) - MAX_ERRORS} more"]
    return found


def oracles_errors(doc: dict, uuids_doc: dict | None = None) -> list[str]:
    """Validate AllOracles.json against its schema, key==oracleId invariant, and live Uuids.json oracles."""
    out: list[str] = []
    data = doc.get("data", {})
    key_mismatches = [
        f"AllOracles.json: {key}: "
        + (f"oracleId is {rec['oracleId']}, not its key" if "oracleId" in rec else "has no oracleId")
        for key, rec in data.items()
        if not isinstance(rec, dict) or rec.get("oracleId") != key
    ]
    out += key_mismatches[:MAX_ERRORS]
    if len(key_mismatches) > MAX_ERRORS:
        out.append(f"AllOracles.json: and {len(key_mismatches) - MAX_ERRORS} more")

    validator = Draft202012Validator(oracles_schema(), format_checker=FormatChecker())
    found = [f"AllOracles.json: {e.json_path}: {e.message}" for e in validator.iter_errors(doc)]
    out += found[:MAX_ERRORS]
    if len(found) > MAX_ERRORS:
        out.append(f"AllOracles.json: and {len(found) - MAX_ERRORS} more")

    if not out and uuids_doc is not None:
        live_oracles = {
            u for u, entry in uuids_doc.get("data", {}).get("oracles", {}).items()
            if entry.get("status") != "retired"
        }
        doc_oracles = set(data)
        missing = sorted(live_oracles - doc_oracles)
        extra = sorted(doc_oracles - live_oracles)
        out += [f"AllOracles.json: missing live oracle UUID {u} from Uuids.json" for u in missing[:MAX_ERRORS]]
        out += [f"AllOracles.json: oracle UUID {u} is not a live oracle in Uuids.json" for u in extra[:MAX_ERRORS]]
    return out


def changes_schema() -> dict:
    """Release schema for Changes.json (structured dataset diff against a baseline release/ref)."""
    totals = {
        "type": "object",
        "additionalProperties": False,
        "required": ["sets", "oracles", "cards", "printings", "products", "banEvents", "errata", "rulings"],
        "properties": {
            k: {"type": "integer", "minimum": 0}
            for k in ("sets", "oracles", "cards", "printings", "products", "banEvents", "errata", "rulings")
        },
    }
    field_change = {
        "type": "object",
        "additionalProperties": False,
        "required": ["id", "fields"],
        "properties": {
            "id": {"type": "string", "minLength": 1},
            "fields": {"type": "array", "minItems": 1, "items": {"type": "string", "minLength": 1}},
        },
    }
    oracle_ref = {
        "type": "object",
        "additionalProperties": False,
        "required": ["oracleId", "name"],
        "properties": {
            "oracleId": {"type": "string", "minLength": 1},
            "name": {"type": "string", "minLength": 1},
            "subtitle": {"type": "string", "minLength": 1},
        },
    }
    status_change = {
        "type": "object",
        "additionalProperties": False,
        "required": ["id", "before", "after"],
        "properties": {
            "id": {"type": "string", "minLength": 1},
            "before": {"type": ["string", "null"]},
            "after": {"type": ["string", "null"]},
        },
    }
    str_list = {"type": "array", "items": {"type": "string", "minLength": 1}}
    int_map = {"type": "object", "additionalProperties": {"type": "integer", "minimum": 0}}
    summary_counts = (
        "setsAdded", "setsRemoved", "setsChanged",
        "oraclesAdded", "oraclesRemoved",
        "cardsAdded", "cardsRemoved", "cardsChanged",
        "printingsAdded", "printingsRemoved",
        "productsAdded", "productsRemoved", "productsStatusChanged",
        "banEventsAdded", "banEventsRemoved",
    )
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "rbjson Changes.json",
        "description": "Machine-readable release diff comparing the dataset against a baseline release or git ref.",
        "type": "object",
        "additionalProperties": False,
        "required": ["meta", "data"],
        "properties": {
            "meta": _companion_meta(),
            "data": {
                "type": "object",
                "additionalProperties": False,
                "required": ["baseline", "summary", "sets", "oracles", "cards", "printings", "products", "banEvents"],
                "properties": {
                    "baseline": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["ref"],
                        "properties": {
                            "ref": {"type": "string", "minLength": 1},
                            "commit": {"type": "string", "pattern": "^[0-9a-f]{40}$"},
                        },
                    },
                    "summary": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["before", "after", *summary_counts],
                        "properties": {
                            "before": totals,
                            "after": totals,
                            **{k: {"type": "integer", "minimum": 0} for k in summary_counts},
                        },
                    },
                    "sets": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["added", "removed", "changed"],
                        "properties": {
                            "added": str_list,
                            "removed": str_list,
                            "changed": {"type": "array", "items": field_change},
                        },
                    },
                    "oracles": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["added", "removed"],
                        "properties": {
                            "added": {"type": "array", "items": oracle_ref},
                            "removed": {"type": "array", "items": oracle_ref},
                        },
                    },
                    "cards": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["added", "removed", "changed"],
                        "properties": {
                            "added": str_list,
                            "removed": str_list,
                            "changed": {"type": "array", "items": field_change},
                        },
                    },
                    "printings": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["added", "removed", "byLanguageAdded", "byLanguageRemoved"],
                        "properties": {
                            "added": str_list,
                            "removed": str_list,
                            "byLanguageAdded": int_map,
                            "byLanguageRemoved": int_map,
                        },
                    },
                    "products": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["added", "removed", "statusChanged"],
                        "properties": {
                            "added": str_list,
                            "removed": str_list,
                            "statusChanged": {"type": "array", "items": status_change},
                        },
                    },
                    "banEvents": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["added", "removed"],
                        "properties": {
                            "added": str_list,
                            "removed": str_list,
                        },
                    },
                },
            },
        },
    }


def changes_errors(doc: dict) -> list[str]:
    """Schema validation errors for Changes.json, at most MAX_ERRORS."""
    validator = Draft202012Validator(changes_schema(), format_checker=FormatChecker())
    found = [f"Changes.json: {e.json_path}: {e.message}" for e in validator.iter_errors(doc)]
    if len(found) > MAX_ERRORS:
        return [*found[:MAX_ERRORS], f"Changes.json: and {len(found) - MAX_ERRORS} more"]
    return found
