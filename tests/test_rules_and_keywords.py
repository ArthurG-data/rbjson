"""Tests for official card text, Equipment effects, inline symbols, keywords, and AllRules.json."""
from __future__ import annotations

import copy

import pytest

import build
import import_gallery
import import_rules
import keywords
import rbjson
import release_schema
import uuids
import validate

# Every one of the 59 distinct bracketed tokens observed across Riot's English card gallery.
OBSERVED_BRACKET_TOKENS: dict[str, str | None] = {
    ">": None,
    ">>": None,
    "NO TEXT": None,
    "ADD": "Add",
    "Accelerate": "Accelerate",
    "Action": "Action",
    "Add": "Add",
    "Ambush": "Ambush",
    "Assault": "Assault",
    "Assault 2": "Assault",
    "Assault 3": "Assault",
    "Assault 4": "Assault",
    "Backline": "Backline",
    "Buff": "Buff",
    "Burn 1": "Burn",
    "Burn 2": "Burn",
    "Burn 3": "Burn",
    "Burn 7": "Burn",
    "Deathknell": "Deathknell",
    "Deflect": "Deflect",
    "Deflect 2": "Deflect",
    "Deflect 3": "Deflect",
    "Deploy": "Deploy",
    "Disarm": "Disarm",
    "Disarm 2": "Disarm",
    "Empower": "Empower",
    "Empowered": "Empowered",
    "Equip": "Equip",
    "Flow": "Flow",
    "Ganking": "Ganking",
    "Hidden": "Hidden",
    "Hunt": "Hunt",
    "Hunt 2": "Hunt",
    "Hunt 3": "Hunt",
    "Legion": "Legion",
    "Level": "Level",
    "Level 3": "Level",
    "Level 6": "Level",
    "Level 11": "Level",
    "Level 16": "Level",
    "Mighty": "Mighty",
    "Predict": "Predict",
    "Predict 2": "Predict",
    "Predict 3": "Predict",
    "Predict 5": "Predict",
    "Quick-Draw": "Quick-Draw",
    "Reaction": "Reaction",
    "Repeat": "Repeat",
    "Shield": "Shield",
    "Shield 2": "Shield",
    "Shield 3": "Shield",
    "Shield 5": "Shield",
    "Show Off": "Show Off",
    "Stun": "Stun",
    "Tank": "Tank",
    "Temporary": "Temporary",
    "Unique": "Unique",
    "Vision": "Vision",
    "Weaponmaster": "Weaponmaster",
}

OBSERVED_SYMBOLS: tuple[str, ...] = (
    ":rb_might:",
    ":rb_exhaust:",
    ":rb_rune_rainbow:",
    ":rb_rune_fury:",
    ":rb_rune_calm:",
    ":rb_rune_mind:",
    ":rb_rune_body:",
    ":rb_rune_order:",
    ":rb_rune_chaos:",
    ":rb_energy_0:",
    ":rb_energy_1:",
    ":rb_energy_2:",
    ":rb_energy_3:",
    ":rb_energy_4:",
    ":rb_energy_5:",
    ":rb_energy_6:",
    ":rb_energy_7:",
    ":rb_energy_8:",
    ":rb_energy_12:",
)


def test_clean_text_handles_html_entities_bullets_and_placeholders():
    raw = (
        "<p>Choose one —</p>"
        "<ul><li>Move a friendly gear with [Deploy].</li>"
        "<li>[Empowered][&gt;] Give &quot;me&quot; +2 :rb_might:.</li></ul>"
    )
    assert keywords.clean_text(raw) == (
        "Choose one —\n"
        "• Move a friendly gear with [Deploy].\n"
        '• [Empowered][>] Give "me" +2 :rb_might:.'
    )
    assert keywords.clean_text("<p>[NO TEXT]</p>") is None
    assert keywords.clean_text("") is None
    assert keywords.clean_text(None) is None


@pytest.mark.parametrize("token,expected", sorted(OBSERVED_BRACKET_TOKENS.items()))
def test_extract_covers_all_59_observed_tokens(token: str, expected: str | None):
    got = keywords.extract(f"[{token}] Test ability.")
    assert got == ([expected] if expected else [])
    assert keywords.unknown_tokens(f"[{token}] Test ability.") == []


def test_all_19_observed_symbols_are_cataloged_and_extracted():
    assert len(OBSERVED_SYMBOLS) == 19
    for sym in OBSERVED_SYMBOLS:
        assert sym in keywords.KNOWN_SYMBOLS
    sample = " ".join(OBSERVED_SYMBOLS)
    assert keywords.extract_symbols(sample) == sorted(OBSERVED_SYMBOLS)


def test_extract_ignores_reminder_text_and_combines_text_and_effect():
    text = "[Equip] :rb_energy_1::rb_rune_fury: (You may play me as a [Reaction] to attach.)"
    effect = "[Ganking] (I can move from battlefield to battlefield.)"
    assert keywords.extract(text, effect) == ["Equip", "Ganking"]


def test_committed_cards_have_no_unknown_keywords_or_symbols():
    files = rbjson.load_cards()
    with_text = with_effect = with_keywords = with_orientation = with_ko_text = 0
    for body in files.values():
        for card in body["cards"]:
            t = card.get("text")
            ef = card.get("effect")
            if t:
                with_text += 1
            if ef:
                with_effect += 1
            if card.get("keywords"):
                with_keywords += 1
            if card.get("orientation"):
                with_orientation += 1
            if (card.get("texts") or {}).get("ko"):
                with_ko_text += 1
            assert keywords.unknown_tokens(t, ef) == [], f"{card['number']} has unknown keyword tokens"
            for sym in keywords.extract_symbols(t, ef):
                assert sym in keywords.KNOWN_SYMBOLS, f"{card['number']} has unknown symbol {sym}"
    assert with_text > 1200
    assert with_effect >= 35
    assert with_keywords > 700
    assert with_orientation > 1200
    assert with_ko_text > 300


def test_gallery_ignores_reminder_only_variant_text_differences():
    base = {
        "id": "rad-020-167",
        "publicCode": "RAD-020/167",
        "collectorNumber": 20,
        "name": "Mordekaiser",
        "subtitle": "Iron Revenant",
        "cardType": {"type": [{"id": "unit"}], "superType": [{"id": "champion"}]},
        "domain": {"values": [{"id": "fury"}]},
        "rarity": {"value": {"id": "epic"}},
        "cardImage": {"url": "https://example.com/base.png"},
        "orientation": "portrait",
        "text": {"richText": {"body": "<p>[Assault 3] (+3 :rb_might: while I'm an attacker.)</p>"}},
    }
    alt = {
        **base,
        "id": "rad-020a-167",
        "publicCode": "RAD-020a/167",
        "rarity": {"value": {"id": "showcase"}},
        "cardImage": {"url": "https://example.com/alt.png"},
        "text": {"richText": {"body": "<p>[Assault 3]</p>"}},
    }
    files, problems, disagreements = import_gallery.build_files([base, alt], {"RAD"})
    assert problems == []
    assert disagreements == []
    card = files["RAD"]["cards"][0]
    assert card["keywords"] == ["Assault"]
    assert card["orientation"] == "portrait"
    assert "(+3 :rb_might:" in card["text"]


def test_parse_rules_hub_extracts_pdfs_and_patch_notes():
    page = {
        "props": {"pageProps": {"page": {"blades": [
            {"type": "articleMasthead", "title": "Rules Hub", "publishDate": "2026-07-17T00:00:00.000Z"},
            {"type": "articleRichText", "richText": {"body": (
                '<h3>Core Rules</h3><p><a href="https://example.com/core.pdf">Core Rules</a> (<i>last updated: October 9, 2026</i>)</p>'
                '<h3>Tournament Rules</h3><p><a href="https://example.com/tr.pdf">Tournament Rules</a> (<i>last updated: October 9, 2026</i>)</p>'
                '<h3>Patch Notes</h3><ul><li><a href="https://playriftbound.com/en-us/news/announcements/core-rules-radiance-patch-notes">Radiance Patch Notes</a></li></ul>'
            )}},
        ]}}}
    }
    docs = import_rules.parse_rules_hub(page, "en")
    assert [d["id"] for d in docs] == ["core-rules-en", "tournament-rules-en", "patch-notes-rad"]
    assert docs[0]["updated"] == "2026-10-09"
    assert docs[2]["set"] == "RAD"


def test_parse_errata_article_handles_en_and_ko_formats():
    files = {"RAD": {"cards": [{
        "number": "RAD-001",
        "oracleId": "00000000-0000-5000-8000-000000000001",
        "name": "Elnuk Herd",
        "names": {"en": "Elnuk Herd", "ko": "엘누크 무리"},
        "printings": [{"id": "RAD-001"}],
    }]}}
    idx = import_rules.CardIndex(files)

    en_page = {
        "props": {"pageProps": {"page": {"blades": [
            {"type": "articleMasthead", "title": "Radiance Errata Updates", "publishDate": "2026-10-09T16:00:00.000Z"},
            {"type": "articleRichText", "richText": {"body": (
                "<h1>Radiance Cards</h1><h2>Elnuk Herd</h2>"
                "<p><strong>[NEW TEXT]</strong></p><p>Give a friendly unit +3 [M].</p>"
                "<p>▲<br><strong>[OLD TEXT]</strong></p><p>Give another friendly unit +3 [M].</p>"
            )}},
        ]}}}
    }
    doc, entries = import_rules.parse_errata_article(
        {"id": "errata-rad", "set": "RAD", "language": "en", "url": "https://playriftbound.com/en-us/errata"},
        en_page, idx,
    )
    assert doc["publishedAt"] == "2026-10-09"
    assert len(entries) == 1
    assert entries[0]["card"] == "RAD-001"
    assert entries[0]["oracleId"] == "00000000-0000-5000-8000-000000000001"
    assert entries[0]["before"] == "Give another friendly unit +3 [M]."
    assert entries[0]["after"] == "Give a friendly unit +3 [M]."


def test_parse_faq_article_handles_accordions_and_rich_text():
    files = {"RAD": {"cards": [{
        "number": "RAD-167",
        "oracleId": "00000000-0000-5000-8000-000000000002",
        "name": "Neeko",
        "subtitle": "Blending In",
        "printings": [{"id": "RAD-167"}],
    }]}}
    idx = import_rules.CardIndex(files)

    acc_page = {
        "props": {"pageProps": {"page": {"blades": [
            {"type": "articleMasthead", "title": "Origins FAQ", "publishDate": "2025-10-16T00:00:00.000Z"},
            {"type": "articleRichTextAccordion", "header": {"subtitle": "Scoring"}, "groups": [
                {"label": "Q: How do I score?", "content": {"body": "<p>Conquer or hold.</p>"}},
            ]},
        ]}}}
    }
    _, acc_rulings = import_rules.parse_faq_article(
        {"id": "faq-ogn", "set": "OGN", "language": "en", "url": "https://playriftbound.com/en-us/faq-ogn"},
        acc_page, idx,
    )
    assert len(acc_rulings) == 1
    assert acc_rulings[0]["question"] == "How do I score?"
    assert acc_rulings[0]["section"] == "Scoring"
    assert "cards" not in acc_rulings[0]

    rich_page = {
        "props": {"pageProps": {"page": {"blades": [
            {"type": "articleMasthead", "title": "Radiance FAQ", "publishDate": "2026-10-26T16:00:00.000Z"},
            {"type": "articleRichText", "richText": {"body": (
                "<p><strong>Does Neeko, Blending In trigger?</strong></p>"
                "<p>Yes.</p>"
            )}},
        ]}}}
    }
    _, rich_rulings = import_rules.parse_faq_article(
        {"id": "faq-rad", "set": "RAD", "language": "en", "url": "https://playriftbound.com/en-us/faq-rad"},
        rich_page, idx,
    )
    assert len(rich_rulings) == 1
    assert rich_rulings[0]["cards"] == ["RAD-167"]
    assert rich_rulings[0]["oracleIds"] == ["00000000-0000-5000-8000-000000000002"]


def test_committed_rules_data_is_valid_and_builds_all_rules_release():
    sets, files, sealed, rules = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed(), rbjson.load_rules()
    assert rules is not None
    assert len(rules["errata"]["entries"]) >= 90
    assert all("oracleId" in e and "card" in e for e in rules["errata"]["entries"])
    assert len(rules["rulings"]["rulings"]) >= 180

    reg = uuids.load()
    assert validate.offline_errors(sets, files, sealed, reg, rules=rules) == []

    meta = {"version": "0.8.0-dev", "date": "2026-12-14"}
    docs = build.outputs(sets, files, sealed, reg, meta, rules=rules)
    assert "AllRules.json" in docs
    assert "AllRules.schema.json" in docs
    assert release_schema.rules_errors(docs["AllRules.json"]) == []


def test_validate_rules_rejects_broken_references():
    sets, files, sealed, rules = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed(), rbjson.load_rules()
    assert rules is not None
    flat_cards = rbjson.flatten(sets, files, sealed)["cards"]

    bad = copy.deepcopy(rules)
    bad["errata"]["entries"][0]["card"] = "OGN-999"
    errs = rbjson.validate_rules(bad, flat_cards, sets)
    assert any("unknown card OGN-999" in e for e in errs)

    bad2 = copy.deepcopy(rules)
    bad2["rulings"]["rulings"][0]["document"] = "missing-doc"
    errs2 = rbjson.validate_rules(bad2, flat_cards, sets)
    assert any("unknown document missing-doc" in e for e in errs2)
