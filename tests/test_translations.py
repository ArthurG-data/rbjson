import copy

import pytest

import build
import build_translations
import gallery
import import_gallery
import keywords
import rbjson
import release_schema
import uuids
import validate


def _entry(gid, code, name, image, subtitle=None, text=None, effect=None):
    e = {
        "id": gid,
        "publicCode": code,
        "name": name,
        "collectorNumber": int(code.split("-")[1][:3]),
        "rarity": {"value": {"id": "epic"}},
        "cardImage": {"url": image},
        "illustrator": {"values": [{"label": "Kudos Productions"}]},
        "cardType": {"type": [{"id": "unit"}]},
    }
    if subtitle:
        e["subtitle"] = subtitle
    if text:
        e["text"] = {"richText": {"body": f"<p>{text}</p>"}}
    if effect:
        e["effect"] = {"richText": {"body": f"<p>{effect}</p>"}}
    return e


def test_gallery_language_maps_locale_codes_accurately():
    assert gallery.language("en-us") == "en"
    assert gallery.language("ko-kr") == "ko"
    assert gallery.language("zh-cn") == "zh-cn"
    assert gallery.language("fr-fr") == "fr"
    assert gallery.LOCALE["zh-cn"] == "zh-cn"


def test_split_id_and_variant_of_support_zh_cn_printings():
    assert rbjson.split_id("OGN-119~zh-cn") == ("OGN", "OGN-119", "")
    assert rbjson.split_id("OGN-119a~zh-cn") == ("OGN", "OGN-119", "a")
    assert rbjson.split_id("SFD-227*~zh-cn") == ("SFD", "SFD-227", "*")
    assert rbjson.split_id("RAD-R04a~zh-cn") == ("RAD", "RAD-R04", "a")
    assert rbjson.variant_of("OGN-119a~zh-cn") == ""


def test_keywords_clean_text_strips_chinese_no_text_and_fullwidth_reminders():
    assert keywords.clean_text("<p>[无文本]</p>") is None
    assert keywords.strip_reminder("[灵便]（此牌具有[反应]。）\n[装配]:rb_rune_mind:") == "[灵便]\n[装配]:rb_rune_mind:"


def test_merge_locale_handles_two_non_english_locales_cleanly():
    english = [
        _entry("ogn-119-298", "OGN-119/298", "Ahri", "https://r/en-119.png", "Inquisitive",
               text="[Action] (Play on your turn.)"),
        _entry("ogn-119a-298", "OGN-119a/298", "Ahri", "https://r/en-119a.png", "Inquisitive",
               text="[Action] (Play on your turn.)"),
    ]
    korean = [
        _entry("ogn-119-298", "OGN-119/298", "아리", "https://r/ko-119.png", "호기심",
               text="[행동] (내 턴에 사용합니다.)"),
        _entry("ogn-119a-298", "OGN-119a/298", "아리", "https://r/ko-119a.png", "호기심",
               text="[행동] (내 턴에 사용합니다.)"),
    ]
    chinese = [
        _entry("ogn-119-298", "OGN-119/298", "阿狸", "https://r/zh-119.png", "天真绮梦",
               text="[迅捷]（在你的回合打出。）"),
        _entry("ogn-119a-298", "OGN-119a/298", "阿狸", "https://r/zh-119a.png", "天真绮梦",
               text="[迅捷]（在你的回合打出。）"),
    ]
    files, _, _ = import_gallery.build_files(english, {"OGN"})
    added_ko, prob_ko = import_gallery.merge_locale(files, english, korean, "ko")
    added_zh, prob_zh = import_gallery.merge_locale(files, english, chinese, "zh-cn")
    assert added_ko == 2 and prob_ko == []
    assert added_zh == 2 and prob_zh == []
    ahri = files["OGN"]["cards"][0]
    assert [p["id"] for p in ahri["printings"]] == [
        "OGN-119", "OGN-119a", "OGN-119~ko", "OGN-119a~ko", "OGN-119~zh-cn", "OGN-119a~zh-cn"
    ]
    assert ahri["names"] == {"en": "Ahri", "ko": "아리", "zh-cn": "阿狸"}
    assert ahri["subtitles"] == {"en": "Inquisitive", "ko": "호기심", "zh-cn": "天真绮梦"}
    assert set(ahri["texts"]) == {"en", "ko", "zh-cn"}


def test_merge_locale_ignores_stray_unlocalized_cms_duplicate_but_reports_real_extras():
    english = [_entry("ogn-189-298", "OGN-189/298", "Kayn", "https://r/en-189.png", "Unleashed")]
    files, _, _ = import_gallery.build_files(english, {"OGN"})
    # Stray duplicate (like OGN-189/000 in fr-fr) carries an existing English card image URL -> ignored cleanly.
    stray = [_entry("ogn-189-000", "OGN-189/000", "Kayn, Unleashed", "https://r/en-189.png")]
    added, problems = import_gallery.merge_locale(files, english, stray, "fr")
    assert added == 0 and problems == []
    # Genuine unknown localized entry with a distinct image URL -> reported.
    real_extra = [_entry("ogn-999-298", "OGN-999/298", "Mystery", "https://r/fr-999.png")]
    added, problems = import_gallery.merge_locale(files, english, real_extra, "fr")
    assert added == 0 and len(problems) == 1 and "ogn-999-298" in problems[0]


def test_merge_locale_reports_missing_set_release_actionably():
    english = [_entry("sfd-001-221", "SFD-001/221", "Card", "https://r/en-1.png")]
    korean = [_entry("sfd-001-221", "SFD-001/221", "카드", "https://r/ko-1.png")]
    files, _, _ = import_gallery.build_files(english, {"SFD"})
    added, problems = import_gallery.merge_locale(
        files, english, korean, "ko", releases={"SFD": {"en"}}, set_names={"SFD": "스피릿포지드"}
    )
    assert added == 0
    assert problems == [
        "set SFD: the ko gallery has 1 localized printings (스피릿포지드); add a ko release to sets/sets.json"
    ]


def test_committed_data_has_sfd_ko_and_all_six_zh_cn_sets():
    sets = rbjson.load_sets()
    files = rbjson.load_cards()
    by_set = {s["id"]: s for s in sets}
    assert any(r["language"] == "ko" and r.get("releaseDate") == "2026-12-11" for r in by_set["SFD"]["releases"])
    assert any(r["language"] == "ko" and r.get("releaseDate") == "2026-09-18" for r in by_set["OGS"]["releases"])
    for code in ("OGN", "OGS", "SFD", "UNL", "VEN", "RAD"):
        assert any(r["language"] == "zh-cn" and r.get("releaseDate") for r in by_set[code]["releases"]), code

    ko_printings = [p for b in files.values() for c in b["cards"] for p in c["printings"] if rbjson.language(p) == "ko"]
    zh_printings = [p for b in files.values() for c in b["cards"] for p in c["printings"] if rbjson.language(p) == "zh-cn"]
    assert len(ko_printings) == 652
    assert len(zh_printings) == 1376
    assert any(p["id"].startswith("SFD-") and p["id"].endswith("~ko") for p in ko_printings)
    assert any(p["id"] == "OGN-119a~zh-cn" for p in zh_printings)


def test_committed_translations_match_builder_and_validate():
    sets, files, sealed = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed()
    committed = rbjson.load_translations()
    assert committed is not None
    rebuilt = build_translations.build(sets, files)
    assert committed == rebuilt
    assert committed["languages"] == ["en", "ko", "zh-cn"]
    assert len(committed["vocabularies"]["en"]["keywords"]) == 34
    assert len(committed["vocabularies"]["zh-cn"]["keywords"]) == 34
    assert len(committed["vocabularies"]["ko"]["keywords"]) >= 20
    assert committed["sets"]["SFD"] == {"en": "Spiritforged", "ko": "스피릿포지드", "zh-cn": "铸魂淬炼"}

    flat = rbjson.flatten(sets, files, sealed)
    assert set(committed["oracles"]) == {c["oracleId"] for c in flat["cards"].values()}
    assert rbjson.validate_translations(committed, flat["cards"], sets) == []


def test_validate_translations_rejects_unknown_set_or_oracle():
    sets, files = rbjson.load_sets(), rbjson.load_cards()
    flat_cards = rbjson.flatten(sets, files)["cards"]
    tr = copy.deepcopy(rbjson.load_translations())
    tr["sets"]["ZZZ"] = {"en": "Fake"}
    assert any("sets.ZZZ" in e for e in rbjson.validate_translations(tr, flat_cards, sets))

    tr2 = copy.deepcopy(rbjson.load_translations())
    tr2["oracles"]["00000000-0000-0000-0000-000000000000"] = {"names": {"en": "Ghost"}}
    assert any("00000000-0000-0000-0000-000000000000" in e for e in rbjson.validate_translations(tr2, flat_cards, sets))


def test_build_outputs_and_assets_include_all_translations():
    sets, files, sealed = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed()
    rules, translations = rbjson.load_rules(), rbjson.load_translations()
    meta = {"version": "0.8.0-dev", "date": "2026-12-15"}
    docs = build.outputs(sets, files, sealed, uuids.load(), meta, rules=rules, translations=translations)
    assert "AllTranslations.json" in docs
    assert "AllTranslations.schema.json" in docs
    assert release_schema.translations_errors(docs["AllTranslations.json"]) == []

    files_out = build.assets(docs)
    assert "AllTranslations.json" in files_out
    assert "AllTranslations.json.gz" in files_out
    assert "AllTranslations.schema.json" in files_out
    assert "AllTranslations.schema.json.gz" in files_out
    assert validate.offline_errors(sets, files, sealed, uuids.load(), rules=rules, translations=translations) == []

    bad = copy.deepcopy(translations)
    bad["languages"] = []
    with pytest.raises(build.Invalid):
        build.outputs(sets, files, sealed, uuids.load(), meta, rules=rules, translations=bad)
