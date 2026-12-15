import copy
import uuid

import rbjson
import release_schema
import uuids
import uuids_file
from test_uuids import _files, _minted, _printing

META = {"version": "1.0.0", "date": "2026-11-27"}


def _world():
    """Two sets, two cards (three printings), a minted printing and a sealed product, all stamped."""
    registry = uuids.empty()
    sets = [{"id": "OGN", "tcgplayerGroupIds": [1]}, {"id": "OPP"}]
    files = _files(("OGN-001", [_printing("OGN-001"), _printing("OGN-001a")]), ("OGN-002", [_printing("OGN-002")]),
                   ("OPP-OGN269", [_minted("OPP-OGN269.a", 7)]))
    sealed = {"OGN": {"products": [{"id": "box", "identifiers": {"tcgplayerProductIds": [9]}}]}}
    uuids.assign_sets(sets, registry)
    uuids.assign_cards(files, registry)
    uuids.assign_products(sealed, registry)
    return sets, files, sealed, registry


def _doc(sets, files, sealed, registry):
    flat = rbjson.flatten(sets, files, sealed)
    return uuids_file.document(flat, registry, META), flat


def _uuid_of(files, printing_id):
    return next(p["uuid"] for b in files.values() for c in b["cards"] for p in c["printings"] if p["id"] == printing_id)


def test_the_document_validates_and_every_live_record_is_in_it_with_its_id():
    sets, files, sealed, registry = _world()
    doc, flat = _doc(sets, files, sealed, registry)
    assert uuids_file.errors(doc, flat) == []
    assert doc["meta"] == {**META, "uuidsVersion": 1}
    assert set(doc["data"]) == {"printings", "oracles", "sets", "products", "cards", "illustrations"}
    assert doc["data"]["sets"][sets[0]["uuid"]] == {"id": "OGN"}
    p = doc["data"]["printings"][_uuid_of(files, "OGN-001a")]
    assert p == {"id": "OGN-001a", "oracleId": files["OGN"]["cards"][0]["oracleId"]}
    assert doc["data"]["products"][sealed["OGN"]["products"][0]["uuid"]] == {"id": "box"}
    assert doc["data"]["cards"][files["OGN"]["cards"][1]["uuid"]] == {"id": "OGN-002"}


def test_an_oracles_id_is_its_key_without_the_name_prefix():
    sets, files, sealed, registry = _world()
    doc, _ = _doc(sets, files, sealed, registry)
    card = files["OGN"]["cards"][0]
    assert doc["data"]["oracles"][card["oracleId"]] == {"id": rbjson.oracle_key(card)}


def test_an_id_a_record_had_before_is_an_alias_and_never_listed_twice():
    sets, files, sealed, registry = _world()
    u = _uuid_of(files, "OPP-OGN269.a")
    renamed = _files(("OGN-001", [_printing("OGN-001"), _printing("OGN-001a")]), ("OGN-002", [_printing("OGN-002")]),
                     ("OPP-OGN269", [_minted("OPP-OGN269.b", 7)]))
    uuids.assign_cards(renamed, registry)
    doc, flat = _doc(sets, renamed, sealed, registry)
    assert doc["data"]["printings"][u]["id"] == "OPP-OGN269.b"
    assert doc["data"]["printings"][u]["aliases"] == ["OPP-OGN269.a"]
    assert uuids_file.errors(doc, flat) == []


def test_a_record_that_left_is_retired_with_its_last_id_oracle_and_recorded_successors():
    sets, files, sealed, registry = _world()
    gone = _uuid_of(files, "OGN-002")
    card, oracle = files["OGN"]["cards"][1]["uuid"], files["OGN"]["cards"][1]["oracleId"]
    left = _files(("OGN-001", [_printing("OGN-001"), _printing("OGN-001a")]), ("OPP-OGN269", [_minted("OPP-OGN269.a", 7)]))
    uuids.assign_cards(left, registry)
    registry["printings"]["successors"][gone] = [_uuid_of(left, "OGN-001")]
    doc, flat = _doc(sets, left, sealed, registry)
    assert doc["data"]["printings"][gone] == {"status": "retired", "successors": [_uuid_of(left, "OGN-001")],
                                              "id": "OGN-002", "oracleId": oracle}
    assert doc["data"]["cards"][card] == {"status": "retired", "successors": [], "id": "OGN-002"}
    assert doc["data"]["oracles"][oracle]["status"] == "retired"
    assert uuids_file.errors(doc, flat) == []


def test_a_retired_uuid_known_only_by_bridges_takes_the_first_sorted_id_and_the_rest_as_aliases():
    sets, files, sealed, registry = _world()
    dormant = str(uuid.uuid4())
    registry["cards"]["bridges"].update({"id:OGN-900": dormant, "id:OGN-800": dormant, "printing:x": dormant})
    doc, _ = _doc(sets, files, sealed, registry)
    assert doc["data"]["cards"][dormant] == {"status": "retired", "successors": [], "id": "OGN-800",
                                             "aliases": ["OGN-900"]}


def test_a_retired_printing_whose_card_is_gone_takes_its_oracle_from_the_oracle_bridges():
    sets, files, sealed, registry = _world()
    dormant, oracle, card = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    registry["printings"]["keys"]["id:OGN-777"] = dormant
    registry["cards"]["bridges"][f"printing:{dormant}"] = card
    registry["oracles"]["bridges"][f"card:{card}"] = oracle
    doc, _ = _doc(sets, files, sealed, registry)
    assert doc["data"]["printings"][dormant] == {"status": "retired", "successors": [], "id": "OGN-777",
                                                 "oracleId": oracle}


def test_the_check_names_a_wrong_id_a_missing_live_uuid_and_a_wrong_oracle_id():
    sets, files, sealed, registry = _world()
    doc, flat = _doc(sets, files, sealed, registry)
    bad = copy.deepcopy(doc)
    u = _uuid_of(files, "OGN-001")
    bad["data"]["printings"][u]["id"] = "OGN-009"
    bad["data"]["printings"][_uuid_of(files, "OGN-002")]["oracleId"] = str(uuid.uuid4())
    del bad["data"]["sets"][sets[1]["uuid"]]
    found = uuids_file.errors(bad, flat)
    assert any("printing OGN-001" in e and "OGN-009" in e for e in found)
    assert any("printing OGN-002" in e and "oracleId" in e for e in found)
    assert any("set OPP" in e and "not in Uuids.json" in e for e in found)


def test_the_check_names_a_uuid_in_two_kinds_a_successor_of_another_kind_and_an_id_listed_twice():
    sets, files, sealed, registry = _world()
    doc, flat = _doc(sets, files, sealed, registry)
    two = copy.deepcopy(doc)
    two["data"]["oracles"][sets[0]["uuid"]] = {"id": "x"}
    assert any(f"{sets[0]['uuid']} is in oracles and sets" in e for e in uuids_file.errors(two, flat))
    wrong = copy.deepcopy(doc)
    dormant = str(uuid.uuid4())
    wrong["data"]["sets"][dormant] = {"status": "retired", "successors": [_uuid_of(files, "OGN-001")]}
    assert any("successor" in e and dormant in e for e in uuids_file.errors(wrong, flat))
    twice = copy.deepcopy(doc)
    twice["data"]["sets"][sets[1]["uuid"]]["aliases"] = ["OGN"]
    assert any("id OGN is on 2 entries of sets" in e for e in uuids_file.errors(twice, flat))


def test_the_check_validates_the_document_and_the_cards_kind_against_the_schema():
    sets, files, sealed, registry = _world()
    doc, flat = _doc(sets, files, sealed, registry)
    bad = copy.deepcopy(doc)
    bad["meta"]["uuidsVersion"] = 2
    bad["data"]["cards"][files["OGN"]["cards"][0]["uuid"]]["id"] = ""
    found = uuids_file.errors(bad, flat)
    assert any("uuidsVersion" in e for e in found) and any(e.startswith("Uuids.json: $.data.cards") for e in found)


def test_the_committed_registry_builds_a_document_that_passes_its_own_check():
    sets, files, sealed = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed()
    flat = rbjson.flatten(sets, files, sealed)
    doc = uuids_file.document(flat, uuids.load(), META)
    assert uuids_file.errors(doc, flat) == []
    assert release_schema.registry()  # the same registry the check validates through
