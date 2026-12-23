"""Tests for Track 8: provenance (sources.py), editorial governance (decisions.py),
deterministic SQLite packaging (package.py), release changelog (changelog.py), and loss guards (check_losses.py)."""
from __future__ import annotations

import copy
import gzip
import json
import sqlite3

import pytest

import build
import changelog
import check_losses
import decisions
import legality
import package
import rbjson
import release_schema
import sources
import uuids
import validate

# --- Provenance (sources.py) ---


def test_committed_sources_json_is_valid_and_matches_dataset_counts():
    sets, files, sealed, rules = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed(), rbjson.load_rules()
    doc = sources.load()
    assert doc is not None
    assert sources.validate(doc, sets, files, sealed, rules) == []
    assert set(doc["sources"]) == {
        "riot-gallery-en-us",
        "riot-gallery-ko-kr",
        "riot-gallery-zh-cn",
        "riot-rules-hub",
        "tcgcsv-89",
        "cardmarket-22",
    }


def test_sources_build_is_idempotent_and_preserves_fetched_at():
    sets, files, sealed, rules = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed(), rbjson.load_rules()
    existing = sources.load()
    assert existing is not None
    rebuilt = sources.build(sets, files, sealed, rules, existing=existing, as_of="2099-01-01")
    assert rebuilt == existing


def test_sources_validate_detects_stale_counts():
    sets, files, sealed, rules = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed(), rbjson.load_rules()
    doc = copy.deepcopy(sources.load())
    assert doc is not None
    doc["sources"]["tcgcsv-89"]["counts"]["sealed"] += 1
    errors = sources.validate(doc, sets, files, sealed, rules)
    assert any("tcgcsv-89" in e and "do not match data" in e for e in errors)


# --- Editorial governance (decisions.py) ---


def test_committed_editorial_decisions_have_zero_drift():
    sets, files, sealed = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed()
    assert decisions.validate(sets, files, sealed) == []
    counts = decisions.summary()
    assert counts["galleryCorrections"] > 0
    assert counts["sealedDecks"] == 15
    assert counts["cardmarketProductOverrides"] > 0


def test_decisions_detects_dead_print_override_and_conflicting_cardmarket_override(tmp_path):
    sets, files, sealed = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed()

    bad_print = tmp_path / "print_overrides.json"
    bad_print.write_text(json.dumps({
        "stampFinishes": {"metal-best-of": ["foil"]},
        "productOverrides": {"999999999": {"number": "001/298"}},
        "productToSet": {"888888888": "UNKNOWN_SET"},
    }), encoding="utf-8")

    bad_cm = tmp_path / "cardmarket_overrides.json"
    bad_cm.write_text(json.dumps({
        "promoExpansions": {"9999": {"sets": ["NOPE"]}},
        "sealedExpansions": {},
        "ignoreProducts": [847455],
        "productToPrinting": {"847455": "OGN-255", "999999": "DOES-NOT-EXIST"},
        "sealedProductToId": {},
    }), encoding="utf-8")

    errors = decisions.validate(sets, files, sealed, print_path=bad_print, cardmarket_path=bad_cm)
    assert any("999999999" in e for e in errors)
    assert any("UNKNOWN_SET" in e for e in errors)
    assert any("888888888" in e for e in errors)
    assert any("NOPE" in e for e in errors)
    assert any("both ignoreProducts and productToPrinting" in e for e in errors)
    assert any("DOES-NOT-EXIST" in e for e in errors)


def test_validate_offline_errors_enforces_decisions_and_sources_when_enabled():
    sets, files, sealed = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed()
    rules, translations, leg = rbjson.load_rules(), rbjson.load_translations(), legality.load()
    assert validate.offline_errors(
        sets, files, sealed, uuids.load(), None, rules, translations, leg,
        check_decisions=True, sources_doc=sources.load(),
    ) == []


# --- Deterministic SQLite bundle (package.py) ---


def test_sqlite_bundle_is_indexed_fk_clean_and_deterministic(tmp_path):
    sets, files, sealed = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed()
    rules, translations, leg = rbjson.load_rules(), rbjson.load_translations(), legality.load()
    meta = {"version": "0.8.0-rc1", "date": "2026-12-15"}
    docs = build.outputs(
        sets, files, sealed, uuids.load(), meta,
        rules=rules, translations=translations, legality_data=leg,
        sources_doc=sources.load(),
    )

    gz_a = package.build_sqlite_gz(docs)
    gz_b = package.build_sqlite_gz(docs)
    assert gz_a == gz_b  # byte-for-byte deterministic
    assert gz_a[4:8] == bytes(4) and not gz_a[3] & 0x08  # mtime=0, no FNAME

    db_path = tmp_path / "rbjson.sqlite"
    db_path.write_bytes(gzip.decompress(gz_a))
    conn = sqlite3.connect(db_path)
    try:
        assert [r[0] for r in conn.execute("PRAGMA integrity_check;").fetchall()] == ["ok"]
        assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []

        assert conn.execute("SELECT COUNT(*) FROM sets").fetchone()[0] == len(docs["AllSets.json"]["data"])
        assert conn.execute("SELECT COUNT(*) FROM oracles").fetchone()[0] == len(docs["AllOracles.json"]["data"])
        assert conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0] == len(docs["AllCards.json"]["data"])
        assert conn.execute("SELECT COUNT(*) FROM printings").fetchone()[0] == len(docs["AllPrintings.json"]["data"])
        assert conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == len(docs["AllProducts.json"]["data"])
        assert conn.execute("SELECT COUNT(*) FROM errata").fetchone()[0] == len(rules["errata"]["entries"])
        assert conn.execute("SELECT COUNT(*) FROM rulings").fetchone()[0] == len(rules["rulings"]["rulings"])

        # Indexed external identifier lookup works
        hit = conn.execute(
            "SELECT printing_id FROM printing_identifiers WHERE provider='galleryId' AND external_id='ogn-119-298'"
        ).fetchone()
        assert hit == ("OGN-119",)

        # Meta table records version, date, contractVersion, and sources
        meta_rows = dict(conn.execute("SELECT key, value FROM meta").fetchall())
        assert meta_rows["version"] == "0.8.0-rc1"
        assert meta_rows["date"] == "2026-12-15"
        assert "sources" in meta_rows
    finally:
        conn.close()


# --- Release changelog (changelog.py) ---


def test_changelog_diff_and_schema_validation():
    before = {
        "ref": "v0.7.0",
        "commit": "a" * 40,
        "sets": [{"id": "OGN", "type": "booster", "releases": [{"language": "en", "name": "Origins"}]}],
        "files": {
            "OGN": {
                "cards": [{
                    "number": "OGN-001", "name": "Alpha", "type": "unit", "oracleId": "11111111-1111-5111-8111-111111111111",
                    "printings": [{"id": "OGN-001", "collectorNumber": 1, "source": "riot-gallery"}],
                }],
            },
        },
        "sealed": {
            "OGN": {"products": [{"id": "ogn-box", "contentsStatus": "partial", "identifiers": {}}]},
        },
        "events": [],
        "errata": [],
        "rulings": [],
    }
    after = copy.deepcopy(before)
    after["sets"].append({"id": "SFD", "type": "booster", "releases": [{"language": "en", "name": "Spiritforged"}]})
    after["files"]["OGN"]["cards"][0]["text"] = "Draw 1."
    after["files"]["OGN"]["cards"][0]["printings"].append(
        {"id": "OGN-001~zh-cn", "language": "zh-cn", "collectorNumber": 1, "source": "riot-gallery"}
    )
    after["sealed"]["OGN"]["products"][0]["contentsStatus"] = "complete"
    after["events"].append({"id": "2026-03-31-first-bans"})

    diff = changelog.diff_snapshots(before, after, baseline_ref="v0.7.0")
    assert diff["sets"]["added"] == ["SFD"]
    assert diff["cards"]["changed"] == [{"id": "OGN-001", "fields": ["text"]}]
    assert diff["printings"]["added"] == ["OGN-001~zh-cn"]
    assert diff["printings"]["byLanguageAdded"] == {"zh-cn": 1}
    assert diff["products"]["statusChanged"] == [{"id": "ogn-box", "before": "partial", "after": "complete"}]
    assert diff["banEvents"]["added"] == ["2026-03-31-first-bans"]

    doc = {
        "meta": {"version": "0.8.0", "date": "2026-12-15", "sources": sources.meta_summary(sources.load() or {})},
        "data": diff,
    }
    assert release_schema.changes_errors(doc) == []
    md = changelog.render_markdown(diff, version="0.8.0", date="2026-12-15")
    assert "# rbjson 0.8.0" in md and "`SFD`" in md and "`zh-cn`: +1" in md


# --- Shrink/regression loss guard (check_losses.py) ---


def test_check_losses_passes_on_growth_and_catches_drops():
    before = {
        "sets": 9, "oracles": 1127, "cards": 1478, "printings": 2153,
        "printings:en": 1778, "printings:ko": 375,
        "printingsWithImage": 2000, "sealedComplete": 70,
    }
    grown = {**before, "sets": 15, "printings": 3851, "printings:zh-cn": 1376, "sealedComplete": 76}
    assert check_losses.losses(before, grown) == []

    regressed = {**grown, "printings:ko": 300, "sealedComplete": 60}
    found = check_losses.losses(before, regressed)
    assert len(found) == 2
    assert any("printings:ko" in e for e in found)
    assert any("sealedComplete" in e for e in found)

    # Explicit allowlist permits an intentional drop
    assert check_losses.losses(before, regressed, allow={"printings:ko", "sealedComplete"}) == []


def test_check_losses_passes_against_v070_when_tag_exists():
    if not changelog._git(["rev-parse", "--verify", "v0.7.0^{commit}"]):
        pytest.skip("v0.7.0 tag not present in shallow checkout")
    before = changelog.load_snapshot_at("v0.7.0")
    after = changelog.load_current()
    assert check_losses.losses(check_losses.metrics(before), check_losses.metrics(after)) == []


def test_full_build_with_sources_changes_and_sqlite(tmp_path):
    sets, files, sealed = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed()
    rules, translations, leg = rbjson.load_rules(), rbjson.load_translations(), legality.load()
    meta = {"version": "0.8.0-rc1", "date": "2026-12-15"}
    cur = changelog.load_current(sets, files, sealed, leg, rules)
    diff = changelog.diff_snapshots(cur, cur, baseline_ref="HEAD")
    docs = build.outputs(
        sets, files, sealed, uuids.load(), meta,
        rules=rules, translations=translations, legality_data=leg,
        sources_doc=sources.load(), changes=diff,
    )
    assert "sources" in docs["AllSets.json"]["meta"]
    assert "sources" in docs["Uuids.json"]["meta"]
    assert "sources" in docs["AllOracles.json"]["meta"]
    assert "sources" not in docs["AllUuids.json"]["meta"]  # legacy closed meta stays unchanged
    assert "Changes.json" in docs and "Changes.schema.json" in docs

    packed = build.assets(docs)
    assert "rbjson.sqlite.gz" in packed
    assert "CHANGES.md" in packed
    assert "Changes.json.gz" in packed
    sums = packed["SHA256SUMS"].decode("utf-8")
    assert "  rbjson.sqlite.gz\n" in sums
    assert "  CHANGES.md\n" in sums
    assert "  Changes.json\n" in sums
