"""Tests for Track 6 (#30): set taxonomy, card hygiene, layouts, double-faced tokens, and printing treatments."""
from __future__ import annotations

import copy
import json

import illustrations
import keywords
import legality
import rbjson


def test_all_15_sets_have_taxonomy_metadata_and_release_dates():
    sets = rbjson.load_sets()
    by_id = {s["id"]: s for s in sets}
    expected_new = {"LGC", "RWB", "SGN", "T12025", "GRFT", "RXKDA"}
    assert expected_new <= set(by_id)
    assert by_id["LGC"]["cardDataStatus"] == "sealed_only"
    assert by_id["RXKDA"]["tcgplayerAbbreviation"] == "RXK/DA"
    for code in ("RWB", "SGN", "T12025", "GRFT", "RXKDA"):
        assert by_id[code]["type"] == "box"
    for s in sets:
        for rel in s["releases"]:
            assert rel.get("releaseDate"), f"{s['id']} ({rel['language']}) missing releaseDate"
    # Every booster set declares a rotationBlock that matches legality/formats.json
    formats_doc, _ = legality.load()
    std_blocks = {b["id"]: set(b["sets"]) for b in formats_doc["rotationSchedule"]["blocks"]}
    for s in sets:
        if "rotationBlock" in s:
            assert s["id"] in std_blocks[s["rotationBlock"]]


def test_rotation_block_mismatch_is_caught_by_legality_validation():
    sets = copy.deepcopy(rbjson.load_sets())
    files = rbjson.load_cards()
    formats_doc, events_doc = legality.load()
    next(s for s in sets if s["id"] == "OGN")["rotationBlock"] = "block-2"
    errors = legality.validate(sets, files, formats_doc, events_doc)
    assert any("rotationBlock" in e for e in errors)


def test_every_card_has_type_and_domains_and_hygiene_fixes_hold():
    files = rbjson.load_cards()
    by_num = {c["number"]: c for b in files.values() for c in b["cards"]}
    assert all("type" in c for c in by_num.values())
    assert all(c.get("domains") for c in by_num.values())
    # All 4 OGS Legends are normalized without champion superType
    for num in ("OGS-017", "OGS-019", "OGS-021", "OGS-023"):
        assert by_num[num]["type"] == "legend"
        assert "superTypes" not in by_num[num]
    # UNL-120 reminder-stripped text has no stray space before punctuation
    assert " ." not in keywords.strip_reminder(by_num["UNL-120"]["text"])
    # RAD-176* signed printing exists
    assert any(p["id"] == "RAD-176*" and p["isSigned"] for p in by_num["RAD-176"]["printings"])


def test_layouts_and_double_faced_token_faces_are_structured():
    files = rbjson.load_cards()
    cards = [c for b in files.values() for c in b["cards"]]
    assert all("layout" in c for c in cards)
    bf = [c for c in cards if c["type"] == "battlefield" and "token" not in c.get("superTypes", [])]
    assert bf and all(c["layout"] == "battlefield" for c in bf)
    # Token battlefields (UNL-T01, UNL-T03) keep layout="token"
    by_num = {c["number"]: c for c in cards}
    assert by_num["UNL-T01"]["layout"] == "token" and by_num["UNL-T03"]["layout"] == "token"
    dfcs = [c for c in cards if c["layout"] == "double_faced_token"]
    assert len(dfcs) >= 20
    for c in dfcs:
        assert c["type"] == "token"
        assert len(c.get("faces", [])) == 2
        assert all(f["name"] and f["type"] in {"unit", "gear", "battlefield", "token"} for f in c["faces"])
        assert all("token" in f.get("superTypes", []) for f in c["faces"])
        assert all(p["rarity"] == "common" for p in c["printings"])


def test_printing_treatments_and_oversized_legality():
    sets, files = rbjson.load_sets(), rbjson.load_cards()
    flat = rbjson.flatten(sets, files)
    printings = flat["printings"]
    required_flags = ("isOvernumbered", "isAlternateArt", "isSigned", "isFullArt", "isOversized")
    for p in printings.values():
        assert all(isinstance(p[flag], bool) for flag in required_flags)

    # Oversized printings are flagged and never tournament legal
    formats_doc, events_doc = legality.load()
    _, _, printing_leg = legality.compute_legalities(sets, files, formats_doc, events_doc, legality.default_as_of())
    oversized = [p for p in printings.values() if p["isOversized"]]
    assert {p["id"] for p in oversized} >= {
        "OGS-279.oversized", "OGS-288.oversized", "OGS-294.oversized", "OGS-296.oversized",
        "RWB-276a.oversized", "RWB-278a.oversized", "RWB-293a.oversized",
    }
    for p in oversized:
        is_legal, statuses = printing_leg[p["id"]]
        assert is_legal is False
        assert all(v == "not_legal" for v in statuses.values())

    # Serial-numbered T1 printings carry serialized promoType
    for i in range(1, 6):
        pid = f"T12025-T1S00{i}.serial-numbered"
        assert "serialized" in printings[pid].get("promoTypes", [])

    # Signed showcases carry isSigned + isOvernumbered
    assert printings["OGN-299*"]["isSigned"] is True
    assert printings["OGN-299*"]["isOvernumbered"] is True


def test_all_sets_flatten_includes_counts_and_languages():
    sets, files = rbjson.load_sets(), rbjson.load_cards()
    flat = rbjson.flatten(sets, files)
    for code, s in flat["sets"].items():
        if s.get("cardDataStatus") == "sealed_only":
            assert s["cardCount"] == 0 and s["printingCount"] == 0
            assert s["languages"] == sorted({r["language"] for r in s["releases"]})
        else:
            assert s["cardCount"] == len(files[code]["cards"])
            assert s["printingCount"] == sum(len(c["printings"]) for c in files[code]["cards"])
            assert "en" in s["languages"]


def test_review_queues_are_clean_and_finishes_are_complete():
    files = rbjson.load_cards()
    printings = [p for b in files.values() for c in b["cards"] for p in c["printings"]]
    assert all(p.get("finishes") for p in printings)
    assert json.loads((rbjson.ROOT / "review" / "gallery.json").read_text()) == []
    assert json.loads((rbjson.ROOT / "review" / "tcgplayer-89.json").read_text())["unmatched"] == []
    known_groups = {gid for s in rbjson.load_sets() for gid in s.get("tcgplayerGroupIds", [])}
    unmatched_sealed = json.loads((rbjson.ROOT / "review" / "sealed.json").read_text())["unmatched"]
    assert [r for r in unmatched_sealed if r["groupId"] in known_groups] == []


def test_new_printings_illustration_clustering_and_union_both_tables():
    files = rbjson.load_cards()
    cl = illustrations.clusters(files)
    canon_of = {p["id"]: cid for cid, v in cl.items() for p in v["printings"]}
    # GRFT basic runes share art with OGN base runes (even when sameArt and manualSameArt share a key)
    assert canon_of["GRFT-R01c"] == canon_of["OGN-007"]
    assert canon_of["GRFT-R02c"] == canon_of["OGN-042"]
    assert canon_of["GRFT-R03c"] == canon_of["OGN-089"]
    assert canon_of["GRFT-R04c"] == canon_of["OGN-126"]
    assert canon_of["GRFT-R05c"] == canon_of["OGN-166"]
    assert canon_of["GRFT-R06c"] == canon_of["OGN-214"]
    # Oversized, signed, serial-numbered, and Buff token reprints cluster with their base art
    assert canon_of["OGS-279.oversized"] == canon_of["OGN-279"]
    assert canon_of["RWB-276a.oversized"] == canon_of["RWB-276a"]
    assert canon_of["RAD-176*"] == canon_of["RAD-176"]
    assert canon_of["OGN-T01"] == canon_of["UNL-T04"]
    for i in range(1, 6):
        assert canon_of[f"T12025-T1S00{i}.serial-numbered"] == canon_of[f"T12025-T1S00{i}"]
