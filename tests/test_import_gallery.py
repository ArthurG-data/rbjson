import copy
import json
from pathlib import Path

import pytest

import gallery
import import_gallery
import rbjson

FIXTURE = Path(__file__).parent / "fixtures" / "gallery_sample.json"


def _entries():
    return gallery.cards(gallery.blade(json.loads(FIXTURE.read_text(encoding="utf-8"))))


@pytest.mark.parametrize("code, expected", [
    ("OGN-119/298", ("OGN", "OGN-119", "")),
    ("OGN-119a/298", ("OGN", "OGN-119", "a")),
    ("SFD-227*/221", ("SFD", "SFD-227", "*")),
    ("RAD-SP1/005", ("RAD", "RAD-SP1", "")),
    ("RAD-R04a", ("RAD", "RAD-R04", "a")),
    ("UNL-T01", ("UNL", "UNL-T01", "")),
])
def test_parse_code(code, expected):
    assert import_gallery.parse_code(code) == expected


def test_an_unrecognised_code_is_refused():
    with pytest.raises(ValueError):
        import_gallery.parse_code("OGN119")


def test_variants_of_one_number_become_one_card_with_several_printings():
    files, problems, _ = import_gallery.build_files(_entries(), {"OGN", "SFD", "RAD", "UNL"})
    assert problems == []
    ahri = next(c for c in files["OGN"]["cards"] if c["number"] == "OGN-119")
    assert ahri["name"] == "Ahri" and ahri["subtitle"] == "Inquisitive"
    assert ahri["type"] == "unit" and ahri["superTypes"] == ["champion"]
    assert [p["id"] for p in ahri["printings"]] == ["OGN-119", "OGN-119a"]
    assert ahri["printings"][0]["rarity"] == "epic" and ahri["printings"][1]["rarity"] == "showcase"
    assert ahri["printings"][1]["suffix"] == "a" and "suffix" not in ahri["printings"][0]
    assert ahri["printings"][1]["identifiers"] == {"galleryId": "ogn-119a-298", "publicCode": "OGN-119a/298"}


def test_star_variants_runes_tokens_and_promos_keep_their_numbers():
    files, _, _ = import_gallery.build_files(_entries(), {"OGN", "SFD", "RAD", "UNL"})
    ids = {p["id"] for body in files.values() for c in body["cards"] for p in c["printings"]}
    assert {"SFD-227", "SFD-227*", "RAD-SP1", "RAD-R04", "RAD-R04a", "UNL-T01"} <= ids
    rune = next(c for c in files["RAD"]["cards"] if c["number"] == "RAD-R04")
    assert rune["type"] == "rune" and rune["superTypes"] == ["basic"]
    assert [p["id"] for p in rune["printings"]] == ["RAD-R04", "RAD-R04a"]


def test_an_entry_the_gallery_gives_no_type_has_no_type_field():
    entry = {"name": "Mystery", "cardType": {"label": "Card Type", "type": []}, "domain": {"values": []}}
    assert import_gallery.card_facts(entry) == {"name": "Mystery"}


def test_a_variant_that_disagrees_with_its_base_is_reported_and_takes_the_base_facts():
    files, _, disagreements = import_gallery.build_files(_entries(), {"OGN", "SFD", "RAD", "UNL"})
    ahri = next(c for c in files["OGN"]["cards"] if c["number"] == "OGN-119")
    assert ahri["tags"] == ["Ahri", "Ionia"]
    assert disagreements == [{"printing": "OGN-119a", "base": "OGN-119/298", "field": "tags",
                              "printing_value": ["Ahri"], "base_value": ["Ahri", "Ionia"]}]


def test_cards_are_ordered_numbers_then_promos_runes_tokens():
    files, _, _ = import_gallery.build_files(_entries(), {"OGN", "SFD", "RAD", "UNL"})
    assert [c["number"] for c in files["RAD"]["cards"]] == ["RAD-SP1", "RAD-R04"]


def test_an_unknown_set_is_reported_and_skipped():
    files, problems, _ = import_gallery.build_files(_entries(), {"OGN"})
    assert set(files) == {"OGN"}
    assert any("SFD is not in sets/sets.json" in p for p in problems)


def test_a_non_english_locale_marks_its_printings():
    files, _, _ = import_gallery.build_files(_entries(), {"OGN"}, language="fr")
    assert all(p["language"] == "fr" for c in files["OGN"]["cards"] for p in c["printings"])


def test_build_id_is_read_from_the_page():
    assert gallery.build_id('<script>{"buildId":"saXcR0KxRzJ_Rr6squY8u","x":1}</script>') == "saXcR0KxRzJ_Rr6squY8u"
    with pytest.raises(ValueError):
        gallery.build_id("<html></html>")


def _entry(gid, code, name, image, subtitle=None, artist="Kudos Productions"):
    e = {"id": gid, "publicCode": code, "name": name, "collectorNumber": int(code.split("-")[1][:3]),
         "rarity": {"value": {"id": "epic"}}, "cardImage": {"url": image},
         "illustrator": {"values": [{"label": artist}]}, "cardType": {"type": [{"id": "unit"}]}}
    if subtitle:
        e["subtitle"] = subtitle
    return e


def _english():
    return [_entry("ogn-119-298", "OGN-119/298", "Ahri", "https://r/en-119.png", "Inquisitive"),
            _entry("ogn-119a-298", "OGN-119a/298", "Ahri", "https://r/en-119a.png", "Inquisitive"),
            _entry("ogn-004-298", "OGN-004/298", "Brazen Buccaneer", "https://r/en-4.png")]


def _merged(korean):
    english = _english()
    files, _, _ = import_gallery.build_files(english, {"OGN"})
    added, problems = import_gallery.merge_locale(files, english, korean, "ko")
    return files, added, problems


def test_a_korean_entry_with_its_own_image_becomes_a_ko_printing_and_names_the_card():
    korean = [_entry("ogn-119-298", "OGN-119/298", "아리", "https://r/ko-119.png", "호기심", artist="Kudos"),
              _entry("ogn-119a-298", "OGN-119a/298", "아리", "https://r/ko-119a.png", "호기심"),
              _entry("ogn-004-298", "OGN-004/298", "무모한 해적", "https://r/ko-4.png")]
    files, added, problems = _merged(korean)
    assert added == 3 and problems == []
    ahri = next(c for c in files["OGN"]["cards"] if c["number"] == "OGN-119")
    assert [p["id"] for p in ahri["printings"]] == ["OGN-119", "OGN-119a", "OGN-119~ko", "OGN-119a~ko"]
    assert ahri["name"] == "Ahri" and ahri["subtitle"] == "Inquisitive"
    assert ahri["names"] == {"en": "Ahri", "ko": "아리"} and ahri["subtitles"] == {"en": "Inquisitive", "ko": "호기심"}
    ko = ahri["printings"][3]
    assert ko["language"] == "ko" and ko["suffix"] == "a" and ko["image"] == "https://r/ko-119a.png"
    assert ko["collectorNumber"] == 119 and ko["rarity"] == "epic" and ko["artists"] == ["Kudos Productions"]
    assert ko["identifiers"] == {"galleryId": "ogn-119a-298", "publicCode": "OGN-119a/298"}
    assert "finishes" not in ko and "tcgplayer" not in ko
    buccaneer = next(c for c in files["OGN"]["cards"] if c["number"] == "OGN-004")
    assert buccaneer["names"]["ko"] == "무모한 해적" and "subtitles" not in buccaneer


def test_a_korean_entry_whose_image_equals_the_english_one_adds_nothing():
    korean = [_entry("ogn-119-298", "OGN-119/298", "아리", "https://r/en-119.png", "호기심"),
              _entry("ogn-119a-298", "OGN-119a/298", "아리", "https://r/en-119a.png", "호기심"),
              _entry("ogn-004-298", "OGN-004/298", "무모한 해적", "https://r/ko-4.png")]
    files, added, _ = _merged(korean)
    assert added == 1
    ahri = next(c for c in files["OGN"]["cards"] if c["number"] == "OGN-119")
    assert len(ahri["printings"]) == 2 and "names" not in ahri and "subtitles" not in ahri


def test_one_translated_variant_names_the_card_from_the_variant_that_differs():
    korean = [_entry("ogn-119-298", "OGN-119/298", "아리", "https://r/en-119.png", "호기심"),
              _entry("ogn-119a-298", "OGN-119a/298", "아리a", "https://r/ko-119a.png", "호기심a")]
    files, added, _ = _merged(korean)
    ahri = files["OGN"]["cards"][1]
    assert added == 1 and [p["id"] for p in ahri["printings"]] == ["OGN-119", "OGN-119a", "OGN-119a~ko"]
    assert ahri["names"]["ko"] == "아리a"


def test_an_entry_english_lacks_is_reported_and_not_written():
    korean = [_entry("ogn-999-298", "OGN-999/298", "없음", "https://r/ko-999.png")]
    files, added, problems = _merged(korean)
    assert added == 0 and len(problems) == 1 and "ogn-999-298" in problems[0]
    assert sum(len(c["printings"]) for c in files["OGN"]["cards"]) == 3


def test_union_pages_keeps_an_entry_one_read_omits():
    import gallery

    def page(*ids):
        return {"pageProps": {"page": {"blades": [{"type": gallery.BLADE, "cards": {"items": [{"id": i} for i in ids]}}]}}}

    merged = gallery.union_pages(page("a", "c"), page("a", "b", "c"))
    assert [e["id"] for e in gallery.cards(gallery.blade(merged))] == ["a", "c", "b"]

    # Any number of reads: an entry is kept once, from the first read that has it.
    merged = gallery.union_pages(page("a"), page("a", "c"), page("b", "c"))
    assert [e["id"] for e in gallery.cards(gallery.blade(merged))] == ["a", "c", "b"]


def test_the_gallery_is_read_from_the_cache_until_refresh_asks_for_it_again(tmp_path, monkeypatch):
    import gallery
    pages = []

    def live(locale):
        pages.append(locale)
        return {"pageProps": {"page": {"blades": [{"type": gallery.BLADE, "n": len(pages)}]}}}
    monkeypatch.setattr(gallery, "_page", live)
    assert gallery.fetch("en-us", tmp_path)["n"] == 1
    assert gallery.fetch("en-us", tmp_path)["n"] == 1
    assert gallery.fetch("en-us", tmp_path, refresh=True)["n"] == 2
    assert pages == ["en-us", "en-us"]


def test_a_set_the_gallery_no_longer_lists_loses_its_gallery_printings_and_keeps_the_minted_ones():
    def p(pid, source):
        return {"id": pid, "source": source}
    on_disk = {
        "OGN": {"cards": [{"number": "OGN-001", "printings": [p("OGN-001", "riot-gallery")]}]},
        "OLD": {"cards": [{"number": "OLD-001", "printings": [p("OLD-001", "riot-gallery"), p("OLD-001a", "tcgplayer")]},
                          {"number": "OLD-002", "printings": [p("OLD-002", "riot-gallery")]}]},
        "GONE": {"cards": [{"number": "GONE-001", "printings": [p("GONE-001", "riot-gallery")]}]},
        "OPP": {"cards": [{"number": "OPP-OGN001", "printings": [p("OPP-OGN001", "tcgplayer")]}]},
    }
    rest = import_gallery.others(on_disk, {"OGN": {"cards": []}}, {"OGN"})
    assert set(rest) == {"OLD", "GONE", "OPP"}
    assert rest["OLD"] == {"cards": [{"number": "OLD-001", "printings": [p("OLD-001a", "tcgplayer")]}]}
    assert rest["GONE"] is None
    assert rest["OPP"] == on_disk["OPP"]


def test_a_set_the_gallery_still_lists_but_sent_nothing_for_is_kept_whole():
    body = {"cards": [{"number": "SFD-001", "printings": [{"id": "SFD-001", "source": "riot-gallery"}]}]}
    assert import_gallery.others({"SFD": body}, {}, {"SFD"}) == {"SFD": body}


def _tagged(code, tags):
    e = copy.deepcopy(_entries()[0])
    e["id"], e["publicCode"], e["tags"] = code.lower().replace("/", "-"), code, {"tags": tags}
    return e


def _fix(card, gallery_says, printed):
    return {card: {"tags": {"card": card, "field": "tags", "gallery": gallery_says, "printed": printed}}}


def test_a_correction_replaces_what_the_gallery_says_with_what_the_card_prints_on_every_printing():
    entries = [_tagged("OGN-235/298", ["Vi", "Ionia"]), _tagged("OGN-235a/298", ["Vi", "Ionia"])]
    files, _, disagreements = import_gallery.build_files(entries, {"OGN"}, corrections=_fix("OGN-235", ["Vi", "Ionia"], ["Karma", "Ionia"]))
    assert files["OGN"]["cards"][0]["tags"] == ["Karma", "Ionia"]
    assert disagreements == []


def test_a_correction_the_gallery_has_caught_up_with_is_a_note_and_one_it_contradicts_is_a_problem():
    fixes = {**_fix("OGN-235", ["Vi", "Ionia"], ["Karma", "Ionia"]), **_fix("OGN-236", ["A"], ["B"]),
             **_fix("OGN-237", ["A"], ["B"]), **_fix("OGN-238", ["A"], ["B"])}
    entries = [_tagged("OGN-235/298", ["Karma", "Ionia"]), _tagged("OGN-236/298", ["A"]), _tagged("OGN-237/298", ["C"])]
    notes, problems = import_gallery.correction_notes(entries, fixes)
    assert notes == ["mappings/gallery_corrections.json: the gallery now gives OGN-235 its printed tags; remove the correction"]
    assert [p.split(": ", 1)[1][:40] for p in problems] == ["the gallery now gives OGN-237 tags ['C']", "the gallery no longer lists OGN-238"]


def test_the_committed_corrections_name_cards_and_fields_the_importer_knows():
    facts = {"name", "subtitle", "type", "superTypes", "domains", "tags", "text", *import_gallery.SCALARS}
    for number, fixes in import_gallery.load_corrections().items():
        rbjson.split_id(number)
        assert set(fixes) <= facts, number
        assert all(f["gallery"] != f["printed"] and f.get("checked") and f.get("note") for f in fixes.values()), number


def test_reprints_whose_tags_differ_are_listed_for_review():
    card = {"name": "Karma", "subtitle": "Channeler"}
    files = {"OGN": {"cards": [{**card, "number": "OGN-235", "tags": ["Karma", "Ionia"]}]},
             "SFD": {"cards": [{**card, "number": "SFD-237", "tags": ["Karma"]}, {"number": "SFD-001", "name": "X"}]}}
    assert import_gallery.reprint_tags(files) == [
        {"card": "Karma, Channeler", "tags": {"OGN-235": ["Karma", "Ionia"], "SFD-237": ["Karma"]}}]


def test_reprints_whose_tags_differ_only_in_order_are_not_listed():
    card = {"name": "Teemo", "subtitle": "Strategist"}
    files = {"OGN": {"cards": [{**card, "number": "OGN-121", "tags": ["Yordle", "Teemo", "Bandle City"]}]},
             "SFD": {"cards": [{**card, "number": "SFD-230", "tags": ["Teemo", "Bandle City", "Yordle"]}]}}
    assert import_gallery.reprint_tags(files) == []


def test_a_gallery_that_gives_the_printed_tags_in_another_order_has_caught_up():
    fixes = _fix("SFD-230", ["Yordle", "Teemo"], ["Teemo", "Bandle City", "Yordle"])
    notes, problems = import_gallery.correction_notes([_tagged("SFD-230/221", ["Yordle", "Teemo", "Bandle City"])], fixes)
    assert notes == ["mappings/gallery_corrections.json: the gallery now gives SFD-230 its printed tags; remove the correction"]
    assert problems == []


def test_union_pages_deduplicates_repeated_entries_within_the_first_page():
    import gallery

    def page(*ids):
        return {"pageProps": {"page": {"blades": [{"type": gallery.BLADE, "cards": {"items": [{"id": i} for i in ids]}}]}}}

    merged = gallery.union_pages(page("a", "b", "a"), page("b", "c"))
    assert [e["id"] for e in gallery.cards(gallery.blade(merged))] == ["a", "b", "c"]


def test_next_data_extracts_embedded_gallery_props_and_fetch_retries_until_expected_ids_appear(monkeypatch):
    import gallery

    blade = {"type": gallery.BLADE, "cards": {"items": [{"id": "a"}]}}
    html = f'<html><script id="__NEXT_DATA__" type="application/json">{{"props":{{"pageProps":{{"page":{{"blades":[{json.dumps(blade)}]}}}}}}}}</script></html>'
    assert [e["id"] for e in gallery.cards(gallery.blade(gallery.next_data(html)))] == ["a"]
    assert gallery.next_data("<html></html>") is None

    snapshots = [
        {"pageProps": {"page": {"blades": [{"type": gallery.BLADE, "cards": {"items": [{"id": "a"}]}}]}}},
        {"pageProps": {"page": {"blades": [{"type": gallery.BLADE, "cards": {"items": [{"id": "a"}, {"id": "b"}]}}]}}},
    ]
    calls = []

    def fake_page(locale):
        calls.append(locale)
        return snapshots[min(len(calls) - 1, len(snapshots) - 1)]

    monkeypatch.setattr(gallery, "_page", fake_page)
    sleeps = []
    got = gallery.fetch("ko-kr", expect_ids={"a", "b"}, retries=2, retry_delay=5.0, sleep=sleeps.append)
    assert [e["id"] for e in gallery.cards(got)] == ["a", "b"]
    assert len(calls) == 2 and sleeps == [5.0]
