"""Tests for Track 7 (#31): sealed product enrichment, preconstructed decklists, and tools/stats.py."""
from __future__ import annotations

import collections
import copy
import json

import enrich_sealed
import rbjson
import stats


def test_every_curated_decklist_has_exact_composition_and_domain_identity():
    files = rbjson.load_cards()
    card_of_pid = {p["id"]: c for b in files.values() for c in b["cards"] for p in c["printings"]}
    decks, _ = enrich_sealed.load_curated()
    assert len(decks) == 15

    for key, deck in decks.items():
        by_type: collections.Counter[str] = collections.Counter()
        seen: set[str] = set()
        for row in deck["cards"]:
            pid = row["printing"]
            assert pid in card_of_pid, f"{key}: unknown printing {pid}"
            assert pid not in seen, f"{key}: duplicate printing {pid}"
            seen.add(pid)
            by_type[card_of_pid[pid]["type"]] += row["count"]
        total = sum(by_type.values())
        assert total == deck["deckSize"], f"{key}: {total} != {deck['deckSize']}"
        main = by_type["unit"] + by_type["spell"] + by_type["gear"]
        expected_bf = 1 if deck["set"] == "OGS" else 3
        assert by_type["legend"] == 1 and main == 40 and by_type["battlefield"] == expected_bf and by_type["rune"] == 12

        legend = next(card_of_pid[r["printing"]] for r in deck["cards"] if card_of_pid[r["printing"]]["type"] == "legend")
        allowed = set(legend["domains"]) | {"colorless"}
        for row in deck["cards"]:
            card = card_of_pid[row["printing"]]
            assert set(card["domains"]) <= allowed, f"{key}: {row['printing']} domains {card['domains']} outside {allowed}"


def test_sealed_completeness_and_enrichment_idempotence():
    sets, files, sealed = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed()
    products = [p for b in sealed.values() for p in b["products"]]
    assert len(products) == 85
    complete = sum(1 for p in products if p["contentsStatus"] == "complete")
    unknown = sum(1 for p in products if p["contentsStatus"] == "unknown")
    assert unknown == 0
    assert complete / len(products) >= 0.85

    # Champion Decks carry 56 cards + 1 pack; Showdown Decks carry 112 cards + 2 packs; Proving Grounds carries 216 cards
    by_id = {p["id"]: p for p in products}
    for pid in (
        "origins-champion-deck-jinx",
        "origins-champion-deck-viktor",
        "origins-champion-deck-lee-sin",
        "spiritforged-champion-deck-fiora",
        "spiritforged-champion-deck-rumble",
        "unleashed-champion-deck-vi",
        "unleashed-champion-deck-vex",
    ):
        assert sum(r["count"] for r in by_id[pid]["contents"]["cards"]) == 56
        assert by_id[pid]["contents"]["sealed"][0]["count"] == 1
        assert by_id[pid]["contents"]["other"]

    for pid in ("vendetta-showdown-decks-zed-vs-shen", "radiance-showdown-decks-evelynn-vs-seraphine"):
        assert sum(r["count"] for r in by_id[pid]["contents"]["cards"]) == 112
        assert by_id[pid]["contents"]["sealed"][0]["count"] == 2

    assert sum(r["count"] for r in by_id["origins-proving-grounds-box-set"]["contents"]["cards"]) == 216

    # Standard booster box & case counts
    assert by_id["origins-booster-display"]["contents"]["sealed"] == [{"product": "origins-booster-pack", "count": 24}]
    assert by_id["origins-booster-display-case"]["contents"]["sealed"] == [{"product": "origins-booster-display", "count": 6}]
    assert by_id["unleashed-vault-bundle-case"]["contents"]["sealed"] == [{"product": "unleashed-vault-bundle", "count": 12}]

    # Enriching an already-enriched copy is a clean no-op
    before = copy.deepcopy(sealed)
    decks, curated = enrich_sealed.load_curated()
    enrich_sealed.enrich(sealed, decks, curated)
    assert sealed == before
    assert rbjson.validate(sets, files, sealed) == []


def test_sealed_validation_rejects_complete_without_counts_or_duplicate_cards():
    sets, files, sealed = rbjson.load_sets(), rbjson.load_cards(), copy.deepcopy(rbjson.load_sealed())
    p = sealed["OGN"]["products"][0]
    p["contentsStatus"] = "complete"
    p["contents"] = {"pool": [{"set": "OGN"}]}
    assert any("complete contents need a count" in e for e in rbjson.validate(sets, files, sealed))

    sealed2 = copy.deepcopy(rbjson.load_sealed())
    deck = next(x for x in sealed2["OGN"]["products"] if x["id"] == "origins-champion-deck-jinx")
    deck["contents"]["cards"].append(dict(deck["contents"]["cards"][0]))
    assert any("more than once" in e for e in rbjson.validate(sets, files, sealed2))


def test_stats_dashboard_collect_and_formatters():
    report = stats.collect()
    assert report["totals"]["sets"] == 15
    assert report["totals"]["sealed"] == 85
    assert report["coverage"]["cardType"]["pct"] == 100.0
    assert report["coverage"]["cardDomains"]["pct"] == 100.0
    assert report["coverage"]["printingFinishes"]["pct"] == 100.0
    assert report["coverage"]["sealedComplete"]["pct"] >= 85.0
    assert report["sealed"]["byStatus"]["unknown"] == 0
    assert report["sealed"]["starterDeckCards"] == 832
    assert set(report["bySet"]) == {s["id"] for s in rbjson.load_sets()}

    text = stats.format_report(report)
    assert "rbjson Quality & Coverage Dashboard" in text and "Sealed complete" in text
    md = stats.format_markdown(report)
    assert "| Set | Type |" in md and "`OGN`" in md
    assert json.loads(json.dumps(report))["totals"]["oracles"] == report["totals"]["oracles"]
