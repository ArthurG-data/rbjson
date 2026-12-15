"""Unit tests for legality/ ledger, historical banlist replay, 2028 rotation, AllOracles.json, and Rules Hub parser."""
from __future__ import annotations

import copy
import json

import pytest
from jsonschema import Draft202012Validator, FormatChecker

import build
import legality
import rbjson
import release_schema
import uuids

CALLED_SHOT = "899850c8-519a-553c-8faa-b505432c18a3"       # SFD-122
DRAVEN = "be4bbdda-989d-5be7-8fa4-5f8b4d9fb18e"            # SFD-020
FIGHT_OR_FLIGHT = "f310d30e-e3c6-5b47-a9c4-07691fc9359b"   # OGN-168
STEALTHY_PURSUER = "443ee877-4d88-5787-95f6-f8d90fad24ae"  # OGN-177 / OPP-OGN177
MASTER_YI = "65c11166-ff84-5eac-b162-866e6fd82fcf"         # OGS-019 / OPP-OGS019 (Wuju Bladesman, Starter)
EKKO = "a8f259ee-a328-5e04-8736-f60ac335594a"              # OGN-110
RIVEN = "4c95480b-7c57-5b87-bcd8-424963c97d15"             # RAD-043
ZHONYA = "cf824bda-109d-521f-9009-b0a2f06ef606"            # OGN-077
STAR_SPRING = "85b8fe1c-366e-5e2f-a482-1ad758667aa6"       # UNL-215


def _committed():
    loaded = legality.load()
    assert loaded is not None
    return rbjson.load_sets(), rbjson.load_cards(), loaded[0], loaded[1]


def test_committed_legality_files_and_rotation_schedule_are_valid():
    sets, files, formats_doc, events_doc = _committed()
    assert legality.validate(sets, files, formats_doc, events_doc, as_of="2026-12-15") == []

    fmt_ids = [f["id"] for f in formats_doc["formats"]]
    assert fmt_ids == ["standard", "two_v_two", "korea_standard", "limited", "ffa"]

    rot = formats_doc["rotationSchedule"]
    assert rot["plannedYear"] == 2028
    assert rot["appliesTo"] == ["standard"]
    blocks = {b["id"]: b for b in rot["blocks"]}
    assert blocks["block-1"]["sets"] == ["OGN", "OGS", "SFD", "UNL", "VEN", "RAD"]
    assert "LGC" in blocks["block-2"]["sets"]


@pytest.mark.parametrize("as_of, expected_counts", [
    ("2026-03-30", {"standard": 0, "two_v_two": 0, "korea_standard": 0, "limited": 0, "ffa": 0}),
    ("2026-03-31", {"standard": 7, "two_v_two": 0, "korea_standard": 0, "limited": 0, "ffa": 0}),
    ("2026-07-24", {"standard": 10, "two_v_two": 11, "korea_standard": 0, "limited": 0, "ffa": 0}),
    ("2026-09-18", {"standard": 12, "two_v_two": 13, "korea_standard": 10, "limited": 0, "ffa": 0}),
    ("2026-11-23", {"standard": 22, "two_v_two": 23, "korea_standard": 0, "limited": 0, "ffa": 0}),
    ("2026-12-10", {"standard": 22, "two_v_two": 23, "korea_standard": 0, "limited": 0, "ffa": 0}),
    ("2026-12-11", {"standard": 22, "two_v_two": 23, "korea_standard": 7, "limited": 0, "ffa": 0}),
])
def test_historical_banlist_replay_counts(as_of, expected_counts):
    sets, files, formats_doc, events_doc = _committed()
    doc = legality.document(sets, files, formats_doc, events_doc, as_of)
    actual = {fid: len(fmt["bannedOracleIds"]) for fid, fmt in doc["formats"].items()}
    assert actual == expected_counts


def test_2v2_master_yi_ban_only_applies_to_two_v_two_starting_july_24():
    sets, files, formats_doc, events_doc = _committed()
    before, _, _ = legality.compute_legalities(sets, files, formats_doc, events_doc, "2026-07-23")
    after, _, _ = legality.compute_legalities(sets, files, formats_doc, events_doc, "2026-07-24")
    dec, _, _ = legality.compute_legalities(sets, files, formats_doc, events_doc, "2026-12-15")

    assert before[MASTER_YI][1]["two_v_two"] == "legal"
    assert after[MASTER_YI][1] == {
        "standard": "legal",
        "two_v_two": "banned",
        "korea_standard": "not_legal",  # KR launches 2026-09-18
        "limited": "legal",
        "ffa": "legal",
    }
    assert dec[MASTER_YI][1] == {
        "standard": "legal",
        "two_v_two": "banned",
        "korea_standard": "legal",
        "limited": "legal",
        "ffa": "legal",
    }


def test_korea_standard_pool_and_spiritforged_banlist_transitions():
    sets, files, formats_doc, events_doc = _committed()

    # 2026-09-18: Origins + Proving Grounds launch in Korea; SFD is not released in KR yet.
    sept, _, _ = legality.compute_legalities(sets, files, formats_doc, events_doc, "2026-09-18")
    assert sept[FIGHT_OR_FLIGHT][1]["korea_standard"] == "banned"
    assert sept[EKKO][1]["korea_standard"] == "banned"
    assert sept[CALLED_SHOT][1]["korea_standard"] == "not_legal"  # SFD not in KR yet
    assert sept[RIVEN][1]["korea_standard"] == "not_legal"        # RAD not in KR

    # 2026-11-23: Korea lifts all global bans for Origins Major window.
    nov, _, _ = legality.compute_legalities(sets, files, formats_doc, events_doc, "2026-11-23")
    assert nov[FIGHT_OR_FLIGHT][1]["korea_standard"] == "legal"
    assert nov[EKKO][1]["korea_standard"] == "legal"
    assert nov[ZHONYA][1]["korea_standard"] == "legal"
    assert nov[ZHONYA][1]["standard"] == "banned"
    assert nov[CALLED_SHOT][1]["korea_standard"] == "not_legal"

    # 2026-12-11: Spiritforged launches in Korea with the 7 First Bans.
    dec, _, _ = legality.compute_legalities(sets, files, formats_doc, events_doc, "2026-12-11")
    assert dec[CALLED_SHOT][1]["korea_standard"] == "banned"
    assert dec[DRAVEN][1]["korea_standard"] == "banned"
    assert dec[FIGHT_OR_FLIGHT][1]["korea_standard"] == "banned"
    assert dec[STEALTHY_PURSUER][1]["korea_standard"] == "legal"  # not on KR 7-card ban list
    assert dec[ZHONYA][1]["korea_standard"] == "legal"            # not on KR 7-card ban list
    assert dec[STAR_SPRING][1]["korea_standard"] == "not_legal"   # UNL not released in KR
    assert dec[RIVEN][1]["korea_standard"] == "not_legal"         # RAD not released in KR
    assert dec[CALLED_SHOT][1]["limited"] == "legal"
    assert dec[CALLED_SHOT][1]["ffa"] == "legal"


def test_tokens_and_oversized_printings_are_not_tournament_legal():
    sets, files, formats_doc, events_doc = _committed()
    flat = rbjson.flatten(sets, files, as_of="2026-12-15")

    # Standard token (superTypes: ["token"]) and double-sided token (-T01+T02 collector number).
    for card_num in ("OGN-271", "RAD-T01+T02"):
        card = flat["cards"][card_num]
        oracle = flat["oracles"][card["oracleId"]]
        assert card["isTournamentLegal"] is False
        assert oracle["isTournamentLegal"] is False
        assert all(v == "not_legal" for v in card["legalities"].values())
        assert all(v == "not_legal" for v in oracle["legalities"].values())
        for pid in card["printings"]:
            p = flat["printings"][pid]
            assert p["isTournamentLegal"] is False
            assert all(v == "not_legal" for v in p["legalities"].values())

    # Synthetic oversized printing on a normal tournament-legal card is marked not_legal only on that printing.
    files_copy = copy.deepcopy(files)
    ahri = next(c for c in files_copy["OGN"]["cards"] if c["number"] == "OGN-119")
    oversized = copy.deepcopy(ahri["printings"][0])
    oversized["id"] = "OGN-119.oversized"
    oversized["variant"] = "oversized"
    ahri["printings"].append(oversized)
    _, c_leg, p_leg = legality.compute_legalities(sets, files_copy, formats_doc, events_doc, "2026-12-15")
    assert c_leg["OGN-119"][0] is True
    assert p_leg["OGN-119"][0] is True
    assert p_leg["OGN-119.oversized"][0] is False
    assert all(v == "not_legal" for v in p_leg["OGN-119.oversized"][1].values())


def test_future_set_street_date_gating():
    sets, files, formats_doc, events_doc = _committed()
    sets_copy = copy.deepcopy(sets)
    files_copy = copy.deepcopy(files)
    sets_copy.append({
        "id": "LGC",
        "uuid": "11111111-1111-5111-8111-111111111111",
        "type": "booster",
        "collectorNumberMax": 200,
        "releases": [{
            "language": "en",
            "name": "Legacy",
            "releaseDate": "2027-01-29",
            "source": "https://playriftbound.com/en-us/card-gallery?set=LGC",
        }],
    })
    files_copy["LGC"] = {
        "cards": [{
            "number": "LGC-001",
            "oracleId": "22222222-2222-5222-8222-222222222222",
            "name": "Preview Champion",
            "type": "unit",
            "domains": ["fury"],
            "printings": [{
                "id": "LGC-001",
                "collectorNumber": 1,
                "rarity": "rare",
                "source": "riot-gallery",
                "image": "https://example.com/lgc-001.png",
                "identifiers": {"galleryId": "lgc-001-200", "publicCode": "LGC-001/200"},
            }],
        }],
    }

    before_o, before_c, before_p = legality.compute_legalities(sets_copy, files_copy, formats_doc, events_doc, "2027-01-28")
    assert before_o["22222222-2222-5222-8222-222222222222"][0] is False
    assert all(v == "not_legal" for v in before_o["22222222-2222-5222-8222-222222222222"][1].values())
    assert before_c["LGC-001"][0] is False
    assert before_p["LGC-001"][0] is False

    on_release_o, on_release_c, on_release_p = legality.compute_legalities(
        sets_copy, files_copy, formats_doc, events_doc, "2027-01-29",
    )
    assert on_release_o["22222222-2222-5222-8222-222222222222"][0] is True
    assert on_release_o["22222222-2222-5222-8222-222222222222"][1] == {
        "standard": "legal",
        "two_v_two": "legal",
        "korea_standard": "not_legal",
        "limited": "legal",
        "ffa": "legal",
    }
    assert on_release_c["LGC-001"][0] is True
    assert on_release_p["LGC-001"][0] is True


def test_all_oracles_and_legality_build_and_match_schemas_and_uuids():
    sets, files, sealed = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed()
    meta = {"version": "0.8.0-dev", "date": "2026-12-15"}
    docs = build.outputs(sets, files, sealed, uuids.load(), meta)

    oracles_doc = docs["AllOracles.json"]
    legality_doc = docs["Legality.json"]
    uuids_doc = docs["Uuids.json"]

    assert list(Draft202012Validator(docs["AllOracles.schema.json"], format_checker=FormatChecker()).iter_errors(oracles_doc)) == []
    assert list(Draft202012Validator(docs["Legality.schema.json"], format_checker=FormatChecker()).iter_errors(legality_doc)) == []
    assert release_schema.oracles_errors(oracles_doc, uuids_doc) == []
    assert release_schema.legality_errors(legality_doc) == []

    # Exact parity with live oracles in Uuids.json.
    live_oracles = {u for u, e in uuids_doc["data"]["oracles"].items() if e.get("status") != "retired"}
    assert set(oracles_doc["data"]) == live_oracles

    # Multi-set oracle (Stealthy Pursuer: OGN-177 + OPP-OGN177) has both cards & canonical facts.
    sp = oracles_doc["data"][STEALTHY_PURSUER]
    assert sp["oracleId"] == STEALTHY_PURSUER
    assert sp["name"] == "Stealthy Pursuer"
    assert sp["cardIds"] == ["OGN-177", "OPP-OGN177"]
    assert "OGN-177" in sp["printingIds"]
    assert sp["firstReleasedAt"] == "2025-08-01"
    assert sp["isTournamentLegal"] is True
    assert sp["legalities"]["standard"] == "banned"
    assert sp["legalities"]["korea_standard"] == "legal"


def test_validation_catches_bad_events_and_oracle_mismatches():
    sets, files, formats_doc, events_doc = _committed()

    bad_events = copy.deepcopy(events_doc)
    bad_events["events"][0]["entries"][0]["oracleId"] = "00000000-0000-5000-8000-000000000000"
    assert any("unknown oracleId" in e for e in legality.validate(sets, files, formats_doc, bad_events))

    bad_name = copy.deepcopy(events_doc)
    bad_name["events"][0]["entries"][0]["name"] = "Wrong Card Name"
    assert any("does not match" in e for e in legality.validate(sets, files, formats_doc, bad_name))

    bad_fmt = copy.deepcopy(events_doc)
    bad_fmt["events"][0]["formats"] = ["limited"]
    assert any("usesBanList=false" in e for e in legality.validate(sets, files, formats_doc, bad_fmt))

    bad_order = copy.deepcopy(events_doc)
    bad_order["events"][0], bad_order["events"][1] = bad_order["events"][1], bad_order["events"][0]
    assert any("chronological order" in e for e in legality.validate(sets, files, formats_doc, bad_order))

    docs = build.outputs(sets, files, rbjson.load_sealed(), uuids.load(), {"version": "0.8.0-dev", "date": "2026-12-15"})
    bad_oracles = copy.deepcopy(docs["AllOracles.json"])
    bad_oracles["data"][CALLED_SHOT]["oracleId"] = DRAVEN
    assert any("not its key" in e for e in release_schema.oracles_errors(bad_oracles))


def test_rules_hub_html_parser_and_drift_detection():
    sets, files, formats_doc, events_doc = _committed()
    compiled = legality.document(sets, files, formats_doc, events_doc, "2026-12-15")
    oracle_names = {
        c["oracleId"]: (f"{c['name']}, {c['subtitle']}" if c.get("subtitle") else c["name"])
        for b in files.values() for c in b["cards"]
    }

    # Build realistic EN Rules Hub HTML including Riot's actual spelling variants.
    def _en_display(oid: str, variant_2v2: bool = False) -> str:
        name = oracle_names[oid]
        if name == "The Dreaming Tree":
            return "Dreaming Tree"
        if variant_2v2 and name == "Draven, Vanquisher":
            return "Draven Vanquisher"
        if name == "Wuju Bladesman, Starter":
            return "Master Yi, Wuju Bladesman"
        if name == "Brynhir Thundersong":
            return "Brynhir Thundersong&nbsp;"
        return name.replace("'", "’")

    std_lis = "".join(f"<li>{_en_display(oid)}</li>" for oid in compiled["formats"]["standard"]["bannedOracleIds"])
    two_lis = "".join(f"<li>{_en_display(oid, True)}</li>" for oid in compiled["formats"]["two_v_two"]["bannedOracleIds"])
    en_next = {
        "props": {"pageProps": {"page": {"blades": [{
            "type": "articleRichText",
            "richText": {
                "body": (
                    f"<h3>Constructed Format Legality</h3><figure class=\"table\"><table><tbody><tr><td><ul>{std_lis}</ul></td></tr></tbody></table></figure>"
                    f"<h3>2v2 Constructed Legality</h3><figure class=\"table\"><table><tbody><tr><td><ul>{two_lis}</ul></td></tr></tbody></table></figure>"
                    "<h3>Core Rules</h3>"
                ),
            },
        }]}}},
    }
    ko_next = {
        "props": {"pageProps": {"page": {"blades": [{
            "type": "articleRichText",
            "richText": {
                "body": (
                    "<h3>사전 구성 형식 이용 가능 여부</h3><figure class=\"table\"><table><tbody>"
                    "<tr><td>공격 예고</td><td>꿈꾸는 나무</td></tr>"
                    "<tr><td>드레이븐, 토벌자</td><td>힘의 오벨리스크</td></tr>"
                    "<tr><td>싸우거나 도망치거나</td><td>약탈자의 노</td></tr>"
                    "<tr><td>고철 더미</td><td>&nbsp;</td></tr>"
                    "</tbody></table></figure><h3>핵심 규칙</h3>"
                ),
            },
        }]}}},
    }

    assert legality.diff_against_rules_hub(sets, files, formats_doc, events_doc, en_next, ko_next, "2026-12-15") == []

    # Introduce drift: add Ahri, Inquisitive to live EN Standard table.
    en_drift = json.loads(json.dumps(en_next))
    body = en_drift["props"]["pageProps"]["page"]["blades"][0]["richText"]["body"]
    en_drift["props"]["pageProps"]["page"]["blades"][0]["richText"]["body"] = body.replace(
        "<ul>", "<ul><li>Ahri, Inquisitive</li>", 1,
    )
    drift_errors = legality.diff_against_rules_hub(sets, files, formats_doc, events_doc, en_drift, ko_next, "2026-12-15")
    assert len(drift_errors) == 1
    assert "Ahri, Inquisitive" in drift_errors[0] and "missing from legality/events.json" in drift_errors[0]
