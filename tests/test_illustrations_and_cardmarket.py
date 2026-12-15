import copy

import illustrations
import import_cardmarket as im
import import_tcgcsv
import rbjson
import uuids
import validate
from cardmarket import Product


def _printing(pid, **extra):
    return {
        "id": pid,
        "collectorNumber": 1,
        "rarity": "common",
        "image": f"https://riot/{pid}.png",
        "source": "riot-gallery",
        "identifiers": {"galleryId": pid.lower(), "publicCode": pid},
        **extra,
    }


def _card(number, name, printings, subtitle=None, type="unit", super_types=(), tags=()):
    card = {
        "number": number,
        "name": name,
        "type": type,
        "superTypes": list(super_types),
        "tags": list(tags),
        "printings": printings,
    }
    if subtitle:
        card["subtitle"] = subtitle
    return card


# --- illustrations & illustrationId ---


def test_illustration_clusters_group_languages_same_art_and_manual_overrides():
    files = {
        "OGN": {
            "cards": [
                _card(
                    "OGN-001",
                    "Ahri",
                    [
                        _printing("OGN-001"),
                        _printing("OGN-001~ko", language="ko"),
                        _printing("OGN-001~zh-cn", language="zh-cn"),
                        _printing("OGN-001a", suffix="a"),
                        _printing("OGN-001a~ko", language="ko", suffix="a"),
                        _printing("OGN-001*", suffix="*"),
                    ],
                )
            ]
        },
        "OPP": {
            "cards": [
                _card(
                    "OPP-OGN001",
                    "Ahri",
                    [
                        {
                            "id": "OPP-OGN001.promo",
                            "collectorNumber": 1,
                            "variant": "promo",
                            "rarity": "common",
                            "source": "tcgplayer",
                            "identifiers": {"tcgplayerProductIds": [9001]},
                        }
                    ],
                )
            ]
        },
    }
    mapping = {
        "sameArt": {"OGN-001*": "OGN-001a"},
        "manualSameArt": {"OPP-OGN001.promo": "OGN-001"},
        "splitLanguage": ["OGN-001a~ko"],
    }
    cl = illustrations.clusters(files, mapping)
    p2c = {p["id"]: cid for cid, g in cl.items() for p in g["printings"]}

    # Base EN + KO + ZH-CN + stamped promo share canonical cluster OGN-001
    assert p2c["OGN-001"] == "OGN-001"
    assert p2c["OGN-001~ko"] == "OGN-001"
    assert p2c["OGN-001~zh-cn"] == "OGN-001"
    assert p2c["OPP-OGN001.promo"] == "OGN-001"

    # Unsigned alt-art and signed showcase share canonical cluster OGN-001a
    assert p2c["OGN-001a"] == "OGN-001a"
    assert p2c["OGN-001*"] == "OGN-001a"
    assert p2c["OGN-001a"] != p2c["OGN-001"]

    # Explicitly split language twin stands in its own cluster
    assert p2c["OGN-001a~ko"] == "OGN-001a~ko"


def test_illustration_uuids_stamp_and_bridge_across_canonical_change():
    files = {
        "OGN": {
            "cards": [
                _card("OGN-001", "Ahri", [_printing("OGN-001"), _printing("OGN-001a", suffix="a")]),
            ]
        }
    }
    reg = uuids.empty()
    mapping = {"sameArt": {"OGN-001a": "OGN-001"}, "manualSameArt": {}, "splitLanguage": []}
    uuids.assign_cards(files, reg, illustration_mapping=mapping)
    p0, p1 = files["OGN"]["cards"][0]["printings"]
    assert p0["illustrationId"] == p1["illustrationId"]
    orig_id = p0["illustrationId"]

    # Even if OGN-001 leaves and OGN-001a becomes canonical, the bridge preserves the cluster UUID
    files2 = {
        "OGN": {
            "cards": [
                _card("OGN-001", "Ahri", [_printing("OGN-001a", suffix="a")]),
            ]
        }
    }
    uuids.assign_cards(files2, reg, illustration_mapping={"sameArt": {}, "manualSameArt": {}, "splitLanguage": []})
    assert files2["OGN"]["cards"][0]["printings"][0]["illustrationId"] == orig_id


def test_committed_data_illustration_invariants():
    files = rbjson.load_cards()
    by_id = {p["id"]: p for body in files.values() for c in body["cards"] for p in c["printings"]}
    assert all(p.get("illustrationId") for p in by_id.values())

    # Cross-language twins share illustrationId
    assert by_id["OGN-119"]["illustrationId"] == by_id["OGN-119~ko"]["illustrationId"]
    assert by_id["OGN-119"]["illustrationId"] == by_id["OGN-119~zh-cn"]["illustrationId"]

    # Unsigned and signed showcase pair share illustrationId, distinct from base art
    assert by_id["OGN-303"]["illustrationId"] == by_id["OGN-303*"]["illustrationId"]
    assert by_id["OGN-303"]["illustrationId"] != by_id["OGN-119"]["illustrationId"]

    # Base Fury Rune art spans base + borderless Nexus Night promos, distinct from SFD/UNL cherry-blossom & alt-arts
    base_fury = by_id["OGN-007"]["illustrationId"]
    for pid in ("OGN-007b", "SFD-R01", "UNL-R01", "UNL-R01c", "VEN-R01", "RAD-R01"):
        assert by_id[pid]["illustrationId"] == base_fury
    assert by_id["SFD-R01b"]["illustrationId"] == by_id["UNL-R01b"]["illustrationId"]
    assert by_id["SFD-R01b"]["illustrationId"] != base_fury
    assert by_id["OGN-007a"]["illustrationId"] == by_id["SFD-R01a"]["illustrationId"]
    assert by_id["OGN-007a"]["illustrationId"] != base_fury


# --- imageStatus & imageUris ---


def test_add_images_sets_image_status_and_provider_uris():
    gallery = _printing("OGN-001", identifiers={"galleryId": "g1", "publicCode": "OGN-001/298", "tcgplayerProductIds": [10]})
    gallery_no_tcg = _printing("OGN-002", identifiers={"galleryId": "g2", "publicCode": "OGN-002/298", "tcgplayerProductIds": [99]})
    minted_imaged = {
        "id": "OPP-001",
        "collectorNumber": 1,
        "rarity": "common",
        "source": "tcgplayer",
        "identifiers": {"tcgplayerProductIds": [20]},
    }
    minted_missing = {
        "id": "OPP-002",
        "collectorNumber": 2,
        "rarity": "common",
        "source": "tcgplayer",
        "identifiers": {"tcgplayerProductIds": [99]},
    }
    added = import_tcgcsv.add_images([gallery, gallery_no_tcg, minted_imaged, minted_missing], lambda pid: pid in {10, 20})
    assert added == 1

    assert gallery["imageStatus"] == "official"
    assert gallery["imageUris"] == {
        "riot": "https://riot/OGN-001.png",
        "tcgplayer": import_tcgcsv.IMAGE_URL.format(10),
    }
    assert gallery_no_tcg["imageStatus"] == "official"
    assert gallery_no_tcg["imageUris"] == {"riot": "https://riot/OGN-002.png"}

    assert minted_imaged["imageStatus"] == "highres_scan"
    assert minted_imaged["imageSource"] == "tcgplayer"
    assert minted_imaged["imageUris"] == {"tcgplayer": import_tcgcsv.IMAGE_URL.format(20)}

    assert minted_missing["imageStatus"] == "missing"
    assert "image" not in minted_missing and "imageUris" not in minted_missing


def test_committed_data_image_status_and_uris():
    files = rbjson.load_cards()
    printings = [p for b in files.values() for c in b["cards"] for p in c["printings"]]
    statuses = {p["imageStatus"] for p in printings}
    assert statuses == {"official", "highres_scan", "missing"}
    for p in printings:
        if p["imageStatus"] == "missing":
            assert "image" not in p and "imageUris" not in p
        else:
            assert "image" in p and p.get("imageUris")
            assert p["image"] in p["imageUris"].values()


# --- Cardmarket disambiguation, metacards, overrides, and sealed matching ---


def test_cardmarket_multiversion_disambiguation_and_metacard_id():
    sets = [{"id": "OGN", "cardmarketExpansionIds": [1], "collectorNumberMax": 298}]
    files = {
        "OGN": {
            "cards": [
                _card(
                    "OGN-119",
                    "Ahri",
                    [_printing("OGN-119"), _printing("OGN-119a", suffix="a", rarity="showcase")],
                    subtitle="Inquisitive",
                ),
                _card(
                    "OGN-303",
                    "Ahri",
                    [
                        _printing("OGN-303", collectorNumber=303, rarity="showcase"),
                        _printing("OGN-303*", collectorNumber=303, suffix="*", rarity="showcase"),
                    ],
                    subtitle="Inquisitive",
                ),
            ]
        }
    }
    products = [
        Product(100, 1, "Ahri, Inquisitive", metacard_id=5001),
        Product(101, 1, "Ahri, Inquisitive", metacard_id=5001),
        Product(102, 1, "Ahri, Inquisitive", metacard_id=5001),
        Product(103, 1, "Ahri, Inquisitive", metacard_id=5001),
    ]
    res = im.apply(files, sets, products, overrides={"productToPrinting": {}, "ignoreProducts": [], "promoExpansions": {}})
    by_id = {p["id"]: p for c in files["OGN"]["cards"] for p in c["printings"]}
    assert by_id["OGN-119"]["identifiers"]["cardmarketProductIds"] == [100]
    assert by_id["OGN-119a"]["identifiers"]["cardmarketProductIds"] == [101]
    assert by_id["OGN-303"]["identifiers"]["cardmarketProductIds"] == [102]
    assert by_id["OGN-303*"]["identifiers"]["cardmarketProductIds"] == [103]
    assert all(p["identifiers"]["cardmarketMetacardId"] == 5001 for p in by_id.values())
    assert res["counts"].get("ambiguous", 0) == 0


def test_cardmarket_overrides_ignore_and_sealed_matching():
    sets = [{"id": "OGN", "cardmarketExpansionIds": [1], "collectorNumberMax": 298}]
    files = {"OGN": {"cards": [_card("OGN-001", "Teemo", [_printing("OGN-001")])]}}
    sealed = {
        "OGN": {
            "products": [
                {
                    "id": "origins-booster-display",
                    "set": "OGN",
                    "category": "booster_box",
                    "name": "Origins - Booster Display",
                    "releaseDate": "2025-10-31",
                    "identifiers": {"tcgplayerProductIds": [1]},
                    "contentsStatus": "unknown",
                    "contents": {},
                    "sources": [{"source": "tcgplayer", "url": "https://x"}],
                },
                {
                    "id": "origins-champion-deck-viktor",
                    "set": "OGN",
                    "category": "starter_deck",
                    "name": "Origins - Champion Deck [Viktor]",
                    "releaseDate": "2025-10-31",
                    "identifiers": {"tcgplayerProductIds": [2]},
                    "contentsStatus": "unknown",
                    "contents": {},
                    "sources": [{"source": "tcgplayer", "url": "https://x"}],
                },
            ]
        }
    }
    overrides = {
        "productToPrinting": {"777": "OGN-001"},
        "ignoreProducts": [888],
        "promoExpansions": {"99": {"name": "Promo", "sets": ["PR"]}},
        "sealedExpansions": {"1": "OGN"},
        "sealedProductToId": {},
    }
    singles = [Product(777, 99, "Teemo (Special)", metacard_id=42), Product(888, 1, "Teemo (Korean)")]
    nonsingles = [
        Product(501, 1, "Origins Booster Box", category_name="Riftbound Booster Boxes"),
        Product(502, 1, "Origins Champion Deck: Viktor", category_name="Riftbound Decks"),
        Product(503, 1, "Origins Booster Box (Chinese)", category_name="Riftbound Booster Boxes"),
    ]
    res = im.apply(files, sets, singles, overrides=overrides)
    assert files["OGN"]["cards"][0]["printings"][0]["identifiers"]["cardmarketProductIds"] == [777]
    assert files["OGN"]["cards"][0]["printings"][0]["identifiers"]["cardmarketMetacardId"] == 42
    assert res["counts"]["matched"] == 1

    sres = im.apply_sealed(sealed, sets, nonsingles, overrides=overrides)
    prods = {p["id"]: p for p in sealed["OGN"]["products"]}
    assert prods["origins-booster-display"]["identifiers"]["cardmarketProductIds"] == [501]
    assert prods["origins-champion-deck-viktor"]["identifiers"]["cardmarketProductIds"] == [502]
    assert sres["counts"]["sealed_matched"] == 2


def test_validate_catches_cardmarket_id_collision_between_single_and_sealed_and_missing_online(monkeypatch):
    sets, files, sealed = copy.deepcopy(rbjson.load_sets()), copy.deepcopy(rbjson.load_cards()), copy.deepcopy(rbjson.load_sealed())
    first_single_cm = next(
        p["identifiers"]["cardmarketProductIds"][0]
        for b in files.values()
        for c in b["cards"]
        for p in c["printings"]
        if p["identifiers"].get("cardmarketProductIds")
    )
    sealed["OGN"]["products"][0]["identifiers"]["cardmarketProductIds"] = [first_single_cm]
    errors = rbjson.validate(sets, files, sealed)
    assert any(f"Cardmarket product {first_single_cm} is on" in e for e in errors)

    # Online check validates both singles and sealed against separate catalogs
    monkeypatch.setattr(validate.cardmarket, "singles", lambda cache: [Product(10, 1, "A")])
    monkeypatch.setattr(validate.cardmarket, "nonsingles", lambda cache: [Product(20, 1, "Box")])
    p_flat = {"OGN-001": {"identifiers": {"cardmarketProductIds": [10, 999]}}}
    s_flat = {"box": {"identifiers": {"cardmarketProductIds": [20, 888]}}}
    online_errors = validate.cardmarket_errors(p_flat, s_flat)
    assert any("OGN-001: Cardmarket product 999" in e for e in online_errors)
    assert any("sealed product box: Cardmarket product 888" in e for e in online_errors)
    assert len(online_errors) == 2


def test_committed_cardmarket_coverage_targets():
    files, sealed = rbjson.load_cards(), rbjson.load_sealed()
    en = [p for b in files.values() for c in b["cards"] for p in c["printings"] if rbjson.language(p) == "en"]
    matched_en = [p for p in en if p["identifiers"].get("cardmarketProductIds")]
    assert len(matched_en) / len(en) >= 0.95
    assert all("cardmarketMetacardId" in p["identifiers"] for p in matched_en)

    prods = [p for b in sealed.values() for p in b["products"]]
    matched_sealed = [p for p in prods if p["identifiers"].get("cardmarketProductIds")]
    assert len(matched_sealed) / len(prods) >= 0.60
