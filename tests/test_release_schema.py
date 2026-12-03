import json

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

import release_schema
from test_build import outputs

RECORD_FILES = {"AllSets.json": "setsFile", "AllCards.json": "cardsFile", "AllPrintings.json": "printingsFile",
                "AllProducts.json": "productsFile"}


def shared_registry() -> Registry:
    """What a reader builds from the release: the two shared schemas, registered under their file names."""
    return Registry().with_resources(
        (name, Resource.from_contents(json.loads((release_schema.SHARED / name).read_text(encoding="utf-8"))))
        for name in ("dataset_release.schema.json", "dataset_uuids.schema.json"))


def test_each_record_file_matches_the_release_schema_shipped_beside_it():
    docs = outputs()
    for name in RECORD_FILES:
        schema = docs[name.replace(".json", ".schema.json")]
        assert "$id" not in schema  # so its $ref finds dataset_release.schema.json by file name
        assert list(Draft202012Validator(schema, registry=shared_registry()).iter_errors(docs[name])) == []


def test_each_record_file_passes_the_shared_rules_alone():
    docs = outputs()
    for name, define in RECORD_FILES.items():
        shared = {"$ref": f"dataset_release.schema.json#/$defs/{define}"}
        assert list(Draft202012Validator(shared, registry=shared_registry()).iter_errors(docs[name])) == []


def test_the_source_records_are_closed_by_unevaluated_properties_and_not_additional_properties():
    for name, schema in release_schema.schemas().items():
        record = schema["$defs"]["record"]
        assert record["unevaluatedProperties"] is False and "additionalProperties" not in record, name


def test_a_field_the_source_schemas_do_not_declare_is_refused():
    docs = outputs()
    docs["AllPrintings.json"]["data"]["OGN-119a"]["foo"] = 1
    found = release_schema.errors(docs)
    assert len(found) == 1 and found[0].startswith("AllPrintings.json: $.data['OGN-119a']:") and "'foo'" in found[0]


def test_a_record_whose_id_is_not_its_key_is_refused():
    docs = outputs()
    docs["AllCards.json"]["data"]["OGN-119"]["id"] = "OGN-120"
    assert release_schema.errors(docs) == ["AllCards.json: OGN-119: id is OGN-120, not its key"]


def test_a_printing_without_its_oracle_id_or_a_set_without_its_uuid_is_refused():
    docs = outputs()
    del docs["AllPrintings.json"]["data"]["OGN-119a"]["oracleId"]
    del docs["AllSets.json"]["data"]["OGN"]["uuid"]
    found = release_schema.errors(docs)
    assert any("'oracleId' is a required property" in e for e in found)
    assert any(e.startswith("AllSets.json") and "'uuid' is a required property" in e for e in found)


def test_a_version_with_a_leading_v_is_refused():
    docs = outputs()
    docs["AllSets.json"]["meta"] = {**docs["AllSets.json"]["meta"], "version": "v1.2.3"}
    assert [e for e in release_schema.errors(docs) if e.startswith("AllSets.json: $.meta.version:")]


def test_the_errors_of_a_file_are_capped():
    docs = outputs()
    for p in docs["AllPrintings.json"]["data"].values():
        p["foo"] = 1
    found = [e for e in release_schema.errors(docs) if e.startswith("AllPrintings.json")]
    assert len(found) == release_schema.MAX_ERRORS + 1 and found[-1].endswith("more")
