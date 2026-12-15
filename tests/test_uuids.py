import copy
import json
import uuid

import pytest

import rbjson
import uuids


def _printing(pid, products=(), source="riot-gallery"):
    p = {"id": pid, "collectorNumber": 1, "rarity": "common", "source": source, "identifiers": {}}
    if products:
        p["identifiers"]["tcgplayerProductIds"] = list(products)
    return p


def _minted(pid, *products):
    return _printing(pid, products, "tcgplayer")


def _files(*cards):
    """{set: {"cards": [...]}} from (number, [printing, ...]) pairs."""
    files = {}
    for number, printings in cards:
        files.setdefault(number.split("-")[0], {"cards": []})["cards"].append(
            {"number": number, "name": number, "printings": printings})
    return files


def _run(files, registry):
    uuids.assign_cards(files, registry)
    return {p["id"]: p["uuid"] for b in files.values() for c in b["cards"] for p in c["printings"]}


def _cards(files):
    return {c["number"]: c["uuid"] for b in files.values() for c in b["cards"]}


def _sealed(*products):
    return {"OGN": {"products": [{"id": i, "identifiers": {"tcgplayerProductIds": [pid]}} for i, pid in products]}}


def _products(sealed, registry):
    uuids.assign_products(sealed, registry)
    return {p["id"]: p["uuid"] for p in sealed["OGN"]["products"]}


def test_a_record_seen_first_gets_uuid5_of_its_kind_and_id():
    files = _files(("OGN-001", [_printing("OGN-001")]))
    assert _run(files, uuids.empty()) == {"OGN-001": str(uuid.uuid5(uuids.NAMESPACE, "printings:OGN-001"))}
    assert _cards(files) == {"OGN-001": str(uuid.uuid5(uuids.NAMESPACE, "cards:OGN-001"))}


def test_a_rebuild_from_nothing_gives_every_record_the_uuid_it_had():
    def build():
        return _files(("OGN-001", [_printing("OGN-001"), _printing("OGN-001a")]), ("OPP-OGN001", [_minted("OPP-OGN001.x", 7)]))
    one, two = build(), build()
    _run(one, uuids.empty())
    _run(two, uuids.empty())
    assert one == two


def test_a_second_run_changes_nothing():
    registry = uuids.empty()
    files = _files(("OGN-001", [_printing("OGN-001", [5])]), ("OPP-OGN001", [_minted("OPP-OGN001.x", 7)]))
    _run(files, registry)
    before = copy.deepcopy((files, registry))
    _run(files, registry)
    assert (files, registry) == before


def test_the_uuid_sits_right_after_the_id():
    files = _files(("OGN-001", [_printing("OGN-001")]))
    _run(files, uuids.empty())
    card = files["OGN"]["cards"][0]
    assert list(card)[:2] == ["number", "uuid"]
    assert list(card["printings"][0])[:2] == ["id", "uuid"]


def test_a_minted_printing_whose_id_changes_keeps_its_uuid_through_its_tcgplayer_product():
    registry = uuids.empty()
    u = _run(_files(("OPP-OGN269", [_minted("OPP-OGN269.metal-best-of", 7)])), registry)["OPP-OGN269.metal-best-of"]
    after = _run(_files(("OPP-OGN269", [_minted("OPP-OGN269.metal-best-of-2026", 7)])), registry)
    assert after["OPP-OGN269.metal-best-of-2026"] == u


def test_two_minted_printings_whose_names_swap_keep_the_uuid_of_their_own_product():
    registry = uuids.empty()
    before = _run(_files(("OPP-OGN269", [_minted("OPP-OGN269.a", 7), _minted("OPP-OGN269.b", 8)])), registry)
    after = _run(_files(("OPP-OGN269", [_minted("OPP-OGN269.a", 8), _minted("OPP-OGN269.b", 7)])), registry)
    assert after == {"OPP-OGN269.a": before["OPP-OGN269.b"], "OPP-OGN269.b": before["OPP-OGN269.a"]}


def test_a_sealed_id_that_passes_to_another_product_does_not_take_the_first_products_uuid():
    registry = uuids.empty()
    before = _products(_sealed(("x", 100), ("x-200", 200)), registry)
    # TCGplayer delists product 100, so product 200 is now plain x
    after = _products(_sealed(("x", 200)), registry)
    assert after == {"x": before["x-200"]}
    # and product 100 gets its own back when it returns
    assert _products(_sealed(("x", 100), ("x-200", 200)), registry) == before


def test_a_new_product_relisted_under_a_left_products_id_takes_its_uuid():
    registry = uuids.empty()
    u = _products(_sealed(("origins-booster-display", 100)), registry)["origins-booster-display"]
    assert _products(_sealed(("origins-booster-display", 300)), registry) == {"origins-booster-display": u}


def test_a_minted_printing_the_gallery_starts_listing_keeps_its_uuid():
    registry = uuids.empty()
    u = _run(_files(("OGN-R01", [_minted("OGN-R01", 7)])), registry)["OGN-R01"]
    assert _run(_files(("OGN-R01", [_printing("OGN-R01", [7])])), registry) == {"OGN-R01": u}


def test_a_gallery_printing_keeps_its_uuid_when_tcgplayer_moves_its_product_to_another():
    registry = uuids.empty()
    before = _run(_files(("OGN-001", [_printing("OGN-001", [7]), _printing("OGN-001a")])), registry)
    after = _run(_files(("OGN-001", [_printing("OGN-001"), _printing("OGN-001a", [7])])), registry)
    assert after == before


def test_minted_printings_dropped_by_a_gallery_rebuild_get_their_uuids_back_from_the_next_tcgcsv_run():
    registry = uuids.empty()
    whole = _files(("OGN-001", [_printing("OGN-001", [5]), _minted("OGN-001.metal", 7)]))
    before = _run(copy.deepcopy(whole), registry)
    _run(_files(("OGN-001", [_printing("OGN-001")])), registry)  # import_gallery alone: no products, no minted
    assert _run(copy.deepcopy(whole), registry) == before


def test_a_card_whose_number_changes_keeps_its_uuid_through_its_printings():
    registry = uuids.empty()
    before = _files(("OPP-OGN269", [_minted("OPP-OGN269", 7)]))
    _run(before, registry)
    after = _files(("OPP-SFD269", [_minted("OPP-SFD269", 7)]))
    _run(after, registry)
    assert _cards(after) == {"OPP-SFD269": _cards(before)["OPP-OGN269"]}


def test_a_new_card_does_not_take_the_uuid_of_a_card_still_in_the_data():
    registry = uuids.empty()
    before = _files(("OGN-001", [_printing("OGN-001"), _printing("OGN-001a")]))
    _run(before, registry)
    after = _files(("OGN-001", [_printing("OGN-001")]), ("OGN-002", [_printing("OGN-001a")]))
    _run(after, registry)
    assert _cards(after)["OGN-001"] == _cards(before)["OGN-001"]
    assert _cards(after)["OGN-002"] != _cards(before)["OGN-001"]


def test_printings_and_products_do_not_share_tcgplayer_keys():
    registry = uuids.empty()
    printing = _run(_files(("OGN-R01", [_minted("OGN-R01", 7)])), registry)["OGN-R01"]
    assert _products(_sealed(("bulk-runes", 7)), registry)["bulk-runes"] != printing


def test_two_live_records_on_one_uuid_are_a_conflict():
    registry = uuids.empty()
    _run(_files(("OGN-R01", [_minted("OGN-R01", 7, 8)])), registry)
    with pytest.raises(uuids.Conflict):
        # the printing's two products split into two printings that each name the old UUID
        registry["printings"]["keys"]["tcgplayer:8"] = registry["printings"]["keys"]["tcgplayer:7"]
        _run(_files(("OGN-R01", [_minted("OGN-R01", 7), _minted("OGN-R01a", 8)])), registry)


def test_errors_names_a_missing_uuid_a_wrong_one_and_a_shared_one():
    registry = uuids.empty()
    files = _files(("OGN-001", [_printing("OGN-001")]), ("OGN-002", [_printing("OGN-002")]))
    _run(files, registry)
    assert uuids.errors(files, {}, registry) == []
    cards = files["OGN"]["cards"]
    del cards[0]["printings"][0]["uuid"]
    cards[1]["printings"][0]["uuid"] = cards[1]["uuid"] = str(uuid.uuid4())
    found = uuids.errors(files, {}, registry)
    assert any(e.startswith("printing OGN-001 has no uuid") for e in found)
    assert any(e.startswith("printing OGN-002: uuid") for e in found)
    assert any(e.endswith("is on 2 records") for e in found)


def test_history_allows_new_and_left_records_and_refuses_a_changed_or_dropped_key():
    before = uuids.empty()
    _run(_files(("OGN-001", [_printing("OGN-001")]), ("OGN-002", [_printing("OGN-002")])), before)
    after = copy.deepcopy(before)
    _run(_files(("OGN-001", [_printing("OGN-001")]), ("OGN-003", [_printing("OGN-003")])), after)
    assert uuids.history_errors(before, after) == []
    changed = copy.deepcopy(after)
    keys = changed["printings"]["keys"]
    keys["id:OGN-001"] = str(uuid.uuid4())
    del keys["id:OGN-002"]
    old = before["printings"]["keys"]
    assert uuids.history_errors(before, changed) == [
        f"printing id:OGN-001: its uuid changed from {old['id:OGN-001']} to {keys['id:OGN-001']}",
        f"printing id:OGN-002: its uuid {old['id:OGN-002']} was dropped from data/uuids.json"]


def _card(number, name, subtitle=None, printing=None):
    card = {"number": number, "name": name, "printings": [_printing(printing or number)]}
    if subtitle:
        card["subtitle"] = subtitle
    return card


def _deck(*cards):
    files = {}
    for card in cards:
        files.setdefault(card["number"].split("-")[0], {"cards": []})["cards"].append(card)
    return files


def _oracles(files, registry):
    uuids.assign_cards(files, registry)
    return {c["number"]: c["oracleId"] for b in files.values() for c in b["cards"]}


def test_an_oracle_first_seen_gets_the_oracle_id_rbjson_computes():
    files = _deck(_card("OGN-269", "Sett", "The Boss"))
    assert _oracles(files, uuids.empty()) == {"OGN-269": rbjson.oracle_id(files["OGN"]["cards"][0])}
    assert list(files["OGN"]["cards"][0])[:3] == ["number", "uuid", "oracleId"]


def test_a_card_and_its_reprints_share_one_oracle_id_and_two_subtitles_are_two():
    got = _oracles(_deck(_card("OGN-269", "Sett", "The Boss"), _card("OPP-OGN269", "Sett", "The Boss"),
                         _card("SFD-001", "Sett", "Kingpin")), uuids.empty())
    assert got["OGN-269"] == got["OPP-OGN269"] != got["SFD-001"]


def test_a_renamed_card_and_its_reprints_keep_their_oracle_id():
    registry = uuids.empty()
    before = _oracles(_deck(_card("OGN-269", "Set", "The Boss"), _card("OPP-OGN269", "Set", "The Boss")), registry)
    # Riot fixes the typo on both cards
    after = _oracles(_deck(_card("OGN-269", "Sett", "The Boss"), _card("OPP-OGN269", "Sett", "The Boss")), registry)
    assert after == before


def test_a_reprint_renamed_away_from_its_oracle_gets_a_new_one_and_the_rest_keep_theirs():
    registry = uuids.empty()
    before = _oracles(_deck(_card("OGN-269", "Sett", "The Boss"), _card("OPP-OGN269", "Sett", "The Boss")), registry)
    after = _oracles(_deck(_card("OGN-269", "Sett", "The Boss"), _card("OPP-OGN269", "Sett", "Kingpin")), registry)
    assert after["OGN-269"] == before["OGN-269"]
    assert after["OPP-OGN269"] != before["OPP-OGN269"]


def test_errors_names_a_card_whose_oracle_id_is_not_its_oracles():
    registry = uuids.empty()
    files = _deck(_card("OGN-269", "Sett", "The Boss"), _card("OPP-OGN269", "Sett", "The Boss"))
    _oracles(files, registry)
    assert uuids.errors(files, {}, registry) == []
    files["OPP"]["cards"][0]["oracleId"] = str(uuid.uuid4())
    assert [e for e in uuids.errors(files, {}, registry) if "oracleId" in e] == [
        f"card OPP-OGN269: oracleId {files['OPP']['cards'][0]['oracleId']} is not the one data/uuids.json gives "
        f"name:sett|the boss, {files['OGN']['cards'][0]['oracleId']}: run tools/uuids.py"]


def test_history_refuses_an_oracle_id_that_changed():
    before = uuids.empty()
    _oracles(_deck(_card("OGN-269", "Sett", "The Boss")), before)
    after = copy.deepcopy(before)
    after["oracles"]["keys"]["name:sett|the boss"] = str(uuid.uuid4())
    assert [e.split(":")[0] for e in uuids.history_errors(before, after)] == ["oracle name"]


def test_a_registry_from_before_oracles_reads_with_none():
    old = {k: {"keys": {}, "bridges": {}} for k in ("cards", "printings", "products")}
    assert uuids.parse(json.dumps(old))["oracles"] == {"keys": {}, "bridges": {}, "successors": {}}


def test_a_registry_from_before_sets_and_successors_reads_with_none():
    old = {k: {"keys": {"id:X": "u"}, "bridges": {}} for k in ("cards", "printings", "products", "oracles")}
    registry = uuids.parse(json.dumps(old))
    assert registry["sets"] == {"keys": {}, "bridges": {}, "successors": {}}
    assert registry["illustrations"] == {"keys": {}, "bridges": {}, "successors": {}}
    assert registry["cards"]["successors"] == {} and registry["cards"]["keys"] == {"id:X": "u"}
    assert "sets" in uuids.KINDS and uuids.KINDS[-1] == "illustrations"


# sets

def _sets(*pairs):
    """[set, ...] from (code, [TCGplayer group ids]) pairs."""
    return [{"id": code, "type": "booster", "releases": [{"language": "en", "name": code, "source": "https://x"}],
             **({"tcgplayerGroupIds": groups} if groups else {})} for code, groups in pairs]


def _set_uuids(sets, registry):
    uuids.assign_sets(sets, registry)
    return {s["id"]: s["uuid"] for s in sets}


def test_a_set_first_seen_gets_uuid5_of_sets_and_its_code_right_after_its_id():
    sets = _sets(("OGN", [24344]))
    assert _set_uuids(sets, uuids.empty()) == {"OGN": str(uuid.uuid5(uuids.NAMESPACE, "sets:OGN"))}
    assert list(sets[0])[:3] == ["id", "uuid", "type"]


def test_a_set_keeps_its_uuid_whatever_its_groups_and_a_second_run_changes_nothing():
    registry = uuids.empty()
    u = _set_uuids(_sets(("OGN", [1])), registry)["OGN"]
    before = copy.deepcopy(registry)
    assert _set_uuids(_sets(("OGN", [1, 2])), registry) == {"OGN": u}
    sets = _sets(("OGN", [1, 2]))
    _set_uuids(sets, registry)
    again = copy.deepcopy((sets, registry))
    _set_uuids(sets, registry)
    assert (sets, registry) == again
    assert registry["sets"]["keys"] == before["sets"]["keys"]


def test_a_set_recoded_with_its_tcgplayer_group_keeps_its_uuid():
    registry = uuids.empty()
    u = _set_uuids(_sets(("OGN", [5])), registry)["OGN"]
    assert _set_uuids(_sets(("OGX", [5])), registry) == {"OGX": u}


def test_a_new_set_does_not_take_the_uuid_of_a_set_still_in_the_data():
    registry = uuids.empty()
    both = _set_uuids(_sets(("OGN", [5])), registry)
    after = _set_uuids(_sets(("OGN", [5]), ("OGX", [5])), registry)
    assert after["OGN"] == both["OGN"] != after["OGX"]


def test_errors_names_a_set_with_no_uuid_a_wrong_one_and_a_shared_one():
    registry = uuids.empty()
    sets = _sets(("OGN", []), ("OGS", []), ("SFD", []))
    _set_uuids(sets, registry)
    assert uuids.errors({}, {}, registry, sets) == []
    del sets[0]["uuid"]
    sets[1]["uuid"] = sets[2]["uuid"] = str(uuid.uuid4())
    found = uuids.errors({}, {}, registry, sets)
    assert any(e.startswith("set OGN has no uuid") for e in found)
    assert any(e.startswith("set OGS: uuid") for e in found)
    assert any(e.endswith("is on 2 records") for e in found)


def test_history_refuses_a_set_uuid_that_changed_or_was_dropped_and_a_registry_without_sets_reads_as_none():
    before = uuids.empty()
    _set_uuids(_sets(("OGN", []), ("OGS", [])), before)
    after = copy.deepcopy(before)
    after["sets"]["keys"]["id:OGN"] = str(uuid.uuid4())
    del after["sets"]["keys"]["id:OGS"]
    assert [e.split(":")[0] for e in uuids.history_errors(before, after)] == ["set id", "set id"]
    old = {k: {"keys": {}, "bridges": {}} for k in ("cards", "printings", "products", "oracles")}
    assert uuids.history_errors(uuids.parse(json.dumps(old)), after) == []


# successors

def _successors(registry, kind):
    return registry[kind]["successors"]


def test_an_oracle_merge_records_the_oracle_it_joined_as_the_successor_of_the_one_that_left():
    registry = uuids.empty()
    before = _oracles(_deck(_card("OGN-001", "Alpha"), _card("OGN-002", "Alphq")), registry)
    # Riot fixes the typo: OGN-002 is now Alpha, and joins OGN-001's oracle
    after = _oracles(_deck(_card("OGN-001", "Alpha"), _card("OGN-002", "Alpha")), registry)
    assert after["OGN-002"] == after["OGN-001"] == before["OGN-001"]
    assert _successors(registry, "oracles") == {before["OGN-002"]: [before["OGN-001"]]}


def test_a_card_merge_records_the_card_the_printings_moved_to():
    registry = uuids.empty()
    first = _files(("OGN-001", [_printing("OGN-001")]), ("OGN-002", [_printing("OGN-002")]))
    _run(first, registry)
    before = _cards(first)
    second = _files(("OGN-001", [_printing("OGN-001"), _printing("OGN-002")]))
    _run(second, registry)
    assert _cards(second) == {"OGN-001": before["OGN-001"]}
    assert _successors(registry, "cards") == {before["OGN-002"]: [before["OGN-001"]]}
    assert _successors(registry, "printings") == {}


def test_a_minted_printing_whose_product_moves_to_a_gallery_printing_is_that_printings_predecessor():
    registry = uuids.empty()
    both = _run(_files(("OGN-R01", [_printing("OGN-R01"), _minted("OGN-R01.x", 7)])), registry)
    after = _run(_files(("OGN-R01", [_printing("OGN-R01", [7])])), registry)
    assert after == {"OGN-R01": both["OGN-R01"]}
    assert _successors(registry, "printings") == {both["OGN-R01.x"]: [both["OGN-R01"]]}


def test_a_successor_is_cleared_when_the_record_returns():
    registry = uuids.empty()
    whole = _files(("OGN-R01", [_printing("OGN-R01"), _minted("OGN-R01.x", 7)]))
    both = _run(copy.deepcopy(whole), registry)
    _run(_files(("OGN-R01", [_printing("OGN-R01", [7])])), registry)
    assert _successors(registry, "printings")
    assert _run(copy.deepcopy(whole), registry) == {"OGN-R01": both["OGN-R01"], "OGN-R01.x": both["OGN-R01.x"]}
    assert _successors(registry, "printings") == {}


def test_successors_merge_with_what_is_recorded_and_stay_sorted_and_a_second_run_changes_nothing():
    registry = uuids.empty()
    _run(_files(("OGN-001", [_printing("OGN-001"), _minted("OGN-001.x", 7), _minted("OGN-001.y", 8)])), registry)
    registry["printings"]["successors"]["gone"] = ["zzz"]
    files = _files(("OGN-001", [_printing("OGN-001", [7, 8])]))
    _run(files, registry)
    pairs = _successors(registry, "printings")
    assert pairs["gone"] == ["zzz"] and len(pairs) == 3
    assert [v for k, v in pairs.items() if k != "gone"] == [[files["OGN"]["cards"][0]["printings"][0]["uuid"]]] * 2
    again = copy.deepcopy((files, registry))
    _run(files, registry)
    assert (files, registry) == again


def test_a_sealed_id_that_passes_to_another_product_does_not_make_it_the_first_products_successor():
    registry = uuids.empty()
    _products(_sealed(("x", 100), ("x-200", 200)), registry)
    _products(_sealed(("x", 200)), registry)
    assert _successors(registry, "products") == {}


def test_a_bridge_to_a_uuid_that_left_names_a_successor_when_the_key_names_the_records_own():
    registry = uuids.empty()
    files = _files(("OGN-001", [_printing("OGN-001", [7])]))
    own = _run(files, registry)["OGN-001"]
    gone = str(uuid.uuid5(uuids.NAMESPACE, "printings:gone"))
    registry["printings"]["keys"].update({"tcgplayer:7": own, "id:gone": gone})
    registry["printings"]["bridges"]["tcgplayer:7"] = gone
    _run(files, registry)
    assert _successors(registry, "printings") == {gone: [own]}


def test_save_writes_successors_sorted_and_a_load_gives_them_back(tmp_path):
    registry = uuids.empty()
    registry["cards"]["successors"] = {"b": ["z", "a"], "a": ["c"]}
    uuids.save(registry, tmp_path / "u.json")
    text = (tmp_path / "u.json").read_text(encoding="utf-8")
    assert text.index('"a"') < text.index('"b"')
    assert uuids.load(tmp_path / "u.json")["cards"]["successors"] == {"a": ["c"], "b": ["a", "z"]}


def test_a_backfill_from_an_earlier_registry_records_what_the_rule_would_have():
    registry = uuids.empty()
    first = _files(("OGN-001", [_printing("OGN-001")]), ("OGN-002", [_printing("OGN-002")]))
    _run(first, registry)
    prior = copy.deepcopy(registry)
    second = _files(("OGN-001", [_printing("OGN-001"), _printing("OGN-002")]))
    _run(second, registry)
    registry["cards"]["successors"] = {}  # the registry as it was before successors were recorded
    uuids.backfill_successors(registry, prior, [], second, {})
    assert _successors(registry, "cards") == {_cards(first)["OGN-002"]: [_cards(second)["OGN-001"]]}
    again = copy.deepcopy(registry)
    uuids.backfill_successors(registry, prior, [], second, {})
    assert registry == again


def test_chain_stamping_once_gives_a_bridged_record_its_inherited_uuid():
    import import_gallery
    import import_tcgcsv
    import tcgcsv

    sets = [{"id": "OGN", "type": "booster", "collectorNumberMax": 298,
             "releases": [{"language": "en", "name": "Origins", "source": "https://playriftbound.com/en-us/card-gallery?set=OGN"}]}]
    groups = [{"groupId": 24344, "abbreviation": "OGN", "name": "Origins"}]
    product = tcgcsv.Product(product_id=777, group_id=24344, name="Fury Rune",
                             extended={"Number": "R01", "Rarity": "Common"})

    # First run: gallery omits OGN-R01, so import_tcgcsv mints it and uuids.py stamps it once at the end.
    registry = uuids.empty()
    files_v1 = {}
    import_tcgcsv.apply(files_v1, sets, groups, lambda gid: [product], {777: {"nonfoil"}})
    uuids.assign_cards(files_v1, registry)
    original_uuid = files_v1["OGN"]["cards"][0]["printings"][0]["uuid"]

    # Second run: Riot's gallery starts listing OGN-R01 (without TCGplayer product id yet).
    gallery_entry = {
        "id": "ogn-r01", "publicCode": "OGN-R01", "collectorNumber": 1, "name": "Fury Rune",
        "cardType": {"type": [{"id": "rune"}]}, "domain": {"values": [{"id": "fury"}]},
        "rarity": {"value": {"id": "common"}}, "cardImage": {"url": "https://cdn/ogn-r01.png"},
    }
    files_v2, problems, _ = import_gallery.build_files([gallery_entry], {"OGN"})
    assert problems == []
    # Mid-chain: gallery printing has no uuid yet and no tcgplayer bridge yet.
    assert "uuid" not in files_v2["OGN"]["cards"][0]["printings"][0]
    import_tcgcsv.apply(files_v2, sets, groups, lambda gid: [product], {777: {"nonfoil"}})
    assert "uuid" not in files_v2["OGN"]["cards"][0]["printings"][0]
    # End-of-chain: tools/uuids.py stamps once after import_tcgcsv has attached the bridge.
    uuids.assign_cards(files_v2, registry)
    printing = files_v2["OGN"]["cards"][0]["printings"][0]
    assert printing["source"] == "riot-gallery"
    assert printing["identifiers"]["tcgplayerProductIds"] == [777]
    assert printing["uuid"] == original_uuid


def test_import_tools_do_not_import_or_stamp_uuids():
    import ast
    from pathlib import Path

    tools_dir = Path(uuids.__file__).resolve().parent
    for name in ("import_gallery.py", "import_tcgcsv.py", "import_sealed.py", "import_cardmarket.py"):
        tree = ast.parse((tools_dir / name).read_text(encoding="utf-8"))
        imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
        imported |= {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module}
        assert "uuids" not in imported, f"{name} must not import uuids; only tools/uuids.py stamps UUIDs"


def test_missing_uuid_error_names_the_import_chain_and_uuids_py():
    registry = uuids.empty()
    files = _deck(_card("OGN-001", "Ahri", "Inquisitive"))
    sets = _sets(("OGN", []))
    sealed = _sealed(("origins-booster-pack", 100))
    found = uuids.errors(files, sealed, registry, sets)
    assert found
    for err in found:
        assert "run the import chain, then tools/uuids.py" in err

