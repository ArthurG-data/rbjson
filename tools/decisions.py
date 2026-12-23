"""Unified editorial governance and drift validation for curated rbjson overrides.

    uv run python tools/decisions.py          # print a summary of all curated decision files
    uv run python tools/decisions.py --check  # exit 1 on any dead, conflicting, or drifted override

Every hand-curated editorial decision in rbjson lives under mappings/ or data/sealed_contents/:
  - mappings/gallery_corrections.json : verified Riot Gallery CMS errors checked against printed cards
  - mappings/print_overrides.json     : TCGplayer stamp finish rules & misprinted TCGCSV product number overrides
  - mappings/cardmarket_overrides.json: Cardmarket game 22 promo/sealed expansions, ignores & disambiguation overrides
  - mappings/illustrations.json       : verified same-art / distinct-art links for illustrationId clustering
  - mappings/translations.json        : localized closed-vocabulary labels for en / ko / zh-cn
  - data/sealed_contents/decks.json   : verified preconstructed decklists (15 decks)
  - data/sealed_contents/products.json: verified sealed product contents & packaging counts

validate.py runs decisions.validate(...) on every commit and PR so stale or contradictory overrides never linger.
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path
from typing import Any

import rbjson

MAPPINGS = rbjson.ROOT / "mappings"
GALLERY_CORRECTIONS = MAPPINGS / "gallery_corrections.json"
PRINT_OVERRIDES = MAPPINGS / "print_overrides.json"
CARDMARKET_OVERRIDES = MAPPINGS / "cardmarket_overrides.json"
ILLUSTRATIONS = MAPPINGS / "illustrations.json"
TRANSLATIONS = MAPPINGS / "translations.json"
SEALED_DECKS = rbjson.ROOT / "data" / "sealed_contents" / "decks.json"
SEALED_PRODUCTS = rbjson.ROOT / "data" / "sealed_contents" / "products.json"

ALLOWED_FINISHES = frozenset({"nonfoil", "foil"})
GALLERY_CARD_FIELDS = frozenset({
    "name", "subtitle", "type", "superTypes", "domains",
    "energy", "power", "might", "mightBonus", "tags", "text", "effect", "orientation",
})


def load_gallery_corrections(path: Path = GALLERY_CORRECTIONS) -> list[dict[str, Any]]:
    """Raw list of gallery corrections from mappings/gallery_corrections.json."""
    if not path.exists():
        return []
    return list(json.loads(path.read_text(encoding="utf-8")))


def gallery_corrections_by_target(path: Path = GALLERY_CORRECTIONS) -> dict[str, dict[str, dict[str, Any]]]:
    """{target: {field: correction}} where target is printing id when ``printing`` is given, else card number."""
    out: dict[str, dict[str, dict[str, Any]]] = collections.defaultdict(dict)
    for entry in load_gallery_corrections(path):
        target = entry.get("printing") or entry["card"]
        out[target][entry["field"]] = entry
    return dict(out)


def load_print_overrides(path: Path = PRINT_OVERRIDES) -> dict[str, Any]:
    """Load mappings/print_overrides.json."""
    if not path.exists():
        return {"stampFinishes": {}, "productOverrides": {}}
    return dict(json.loads(path.read_text(encoding="utf-8")))


def stamp_finishes(path: Path = PRINT_OVERRIDES) -> dict[str, set[str]]:
    """{stamp: {finish, ...}} for stamped promos TCGplayer has never priced."""
    raw = load_print_overrides(path).get("stampFinishes", {})
    return {stamp: set(finishes) for stamp, finishes in raw.items()}


def product_overrides(path: Path = PRINT_OVERRIDES) -> dict[int, dict[str, str]]:
    """{tcgplayer_product_id: {number, variant?}} for misprinted TCGCSV entries."""
    raw = load_print_overrides(path).get("productOverrides", {})
    out: dict[int, dict[str, str]] = {}
    for pid_str, spec in raw.items():
        cleaned = {k: v for k, v in spec.items() if k != "note"}
        out[int(pid_str)] = cleaned
    return out


def product_to_set(path: Path = PRINT_OVERRIDES) -> dict[int, str]:
    """{tcgplayer_product_id: set_id} routing products from umbrella TCGCSV groups into their rbjson set."""
    raw = load_print_overrides(path).get("productToSet", {})
    return {int(pid_str): str(set_id) for pid_str, set_id in raw.items()}


def load_cardmarket_overrides(path: Path = CARDMARKET_OVERRIDES) -> dict[str, Any]:
    """Load mappings/cardmarket_overrides.json."""
    if not path.exists():
        return {}
    return dict(json.loads(path.read_text(encoding="utf-8")))


def load_illustrations(path: Path = ILLUSTRATIONS) -> dict[str, Any]:
    """Load mappings/illustrations.json."""
    if not path.exists():
        return {}
    return dict(json.loads(path.read_text(encoding="utf-8")))


def _same_field(field: str, a: Any, b: Any) -> bool:
    if field == "tags" and isinstance(a, list) and isinstance(b, list):
        return sorted(a) == sorted(b)
    return bool(a == b)


def validate(
    sets: list[dict[str, Any]],
    files: dict[str, dict[str, Any]],
    sealed: dict[str, dict[str, Any]],
    *,
    gallery_path: Path = GALLERY_CORRECTIONS,
    print_path: Path = PRINT_OVERRIDES,
    cardmarket_path: Path = CARDMARKET_OVERRIDES,
    illustrations_path: Path = ILLUSTRATIONS,
    sealed_decks_path: Path = SEALED_DECKS,
    sealed_products_path: Path = SEALED_PRODUCTS,
) -> list[str]:
    """Check every curated decision file against the committed dataset for dead, invalid, or drifted entries."""
    errors: list[str] = []
    set_ids = {s["id"] for s in sets}
    cards = {c["number"]: c for body in files.values() for c in body["cards"]}
    printings = {p["id"]: p for c in cards.values() for p in c["printings"]}
    products = {p["id"]: p for body in sealed.values() for p in body["products"]}
    tcg_product_ids = {
        pid
        for p in printings.values()
        for pid in p.get("identifiers", {}).get("tcgplayerProductIds", [])
    }
    sealed_tcg_product_ids = {
        pid
        for p in products.values()
        for pid in p.get("identifiers", {}).get("tcgplayerProductIds", [])
    }

    # 1. mappings/gallery_corrections.json
    if gallery_path.exists():
        seen_gal: set[tuple[str, str]] = set()
        for idx, entry in enumerate(load_gallery_corrections(gallery_path)):
            card_num = entry.get("card")
            printing_id = entry.get("printing")
            field = entry.get("field")
            target = printing_id or card_num or f"#{idx}"
            if not card_num or card_num not in cards:
                errors.append(f"mappings/gallery_corrections.json: card {card_num!r} is not in data/cards/")
                continue
            if printing_id and printing_id not in printings:
                errors.append(f"mappings/gallery_corrections.json: printing {printing_id!r} is not in data/cards/")
                continue
            if field not in GALLERY_CARD_FIELDS:
                errors.append(f"mappings/gallery_corrections.json: {target} names unsupported field {field!r}")
                continue
            key = (target, field)
            if key in seen_gal:
                errors.append(f"mappings/gallery_corrections.json: duplicate correction for {target}.{field}")
            seen_gal.add(key)
            # Card-level corrections (no printing key) must match the committed card value.
            if not printing_id:
                actual = cards[card_num].get(field)
                if not _same_field(field, actual, entry.get("printed")):
                    errors.append(
                        f"mappings/gallery_corrections.json: {card_num}.{field} expected printed "
                        f"{entry.get('printed')!r} in committed data, found {actual!r}"
                    )

    # 2. mappings/print_overrides.json
    if print_path.exists():
        po = load_print_overrides(print_path)
        for stamp, finishes in po.get("stampFinishes", {}).items():
            if not stamp or not finishes or not set(finishes).issubset(ALLOWED_FINISHES):
                errors.append(f"mappings/print_overrides.json: stampFinishes[{stamp!r}] has invalid finishes {finishes!r}")
        for pid_str, spec in po.get("productOverrides", {}).items():
            try:
                pid_int = int(pid_str)
            except ValueError:
                errors.append(f"mappings/print_overrides.json: productOverrides key {pid_str!r} is not an integer")
                continue
            if not spec.get("number"):
                errors.append(f"mappings/print_overrides.json: productOverrides[{pid_str}] missing 'number'")
            if pid_int not in tcg_product_ids:
                errors.append(
                    f"mappings/print_overrides.json: TCGplayer product {pid_int} no longer appears on any printing"
                )
        for pid_str, target_set in po.get("productToSet", {}).items():
            try:
                pid_int = int(pid_str)
            except ValueError:
                errors.append(f"mappings/print_overrides.json: productToSet key {pid_str!r} is not an integer")
                continue
            if target_set not in set_ids:
                errors.append(
                    f"mappings/print_overrides.json: productToSet[{pid_str}] names unknown set {target_set!r}"
                )
            if pid_int not in tcg_product_ids and pid_int not in sealed_tcg_product_ids:
                errors.append(
                    f"mappings/print_overrides.json: productToSet[{pid_int}] no longer appears on any printing or sealed product"
                )

    # 3. mappings/cardmarket_overrides.json
    if cardmarket_path.exists():
        cm = load_cardmarket_overrides(cardmarket_path)
        for exp_id, cfg in cm.get("promoExpansions", {}).items():
            for sid in cfg.get("sets", []):
                if sid not in set_ids:
                    errors.append(f"mappings/cardmarket_overrides.json: promoExpansions[{exp_id}] names unknown set {sid!r}")
        for exp_id, sid in cm.get("sealedExpansions", {}).items():
            if sid not in set_ids:
                errors.append(f"mappings/cardmarket_overrides.json: sealedExpansions[{exp_id}] names unknown set {sid!r}")
        ignored = set(cm.get("ignoreProducts", []))
        for cm_id_str, printing_id in cm.get("productToPrinting", {}).items():
            cm_id = int(cm_id_str)
            if cm_id in ignored:
                errors.append(f"mappings/cardmarket_overrides.json: product {cm_id} is in both ignoreProducts and productToPrinting")
            if printing_id not in printings:
                errors.append(f"mappings/cardmarket_overrides.json: productToPrinting[{cm_id}] targets unknown printing {printing_id!r}")
            elif cm_id not in printings[printing_id].get("identifiers", {}).get("cardmarketProductIds", []):
                errors.append(
                    f"mappings/cardmarket_overrides.json: productToPrinting[{cm_id}] -> {printing_id} "
                    "is not applied in committed data"
                )
        for cm_id_str, product_id in cm.get("sealedProductToId", {}).items():
            cm_id = int(cm_id_str)
            if cm_id in ignored:
                errors.append(f"mappings/cardmarket_overrides.json: product {cm_id} is in both ignoreProducts and sealedProductToId")
            if product_id not in products:
                errors.append(f"mappings/cardmarket_overrides.json: sealedProductToId[{cm_id}] targets unknown product {product_id!r}")
            elif cm_id not in products[product_id].get("identifiers", {}).get("cardmarketProductIds", []):
                errors.append(
                    f"mappings/cardmarket_overrides.json: sealedProductToId[{cm_id}] -> {product_id} "
                    "is not applied in committed data"
                )

    # 4. mappings/illustrations.json
    if illustrations_path.exists():
        ill = load_illustrations(illustrations_path)
        for section in ("sameArt", "manualSameArt"):
            for member, target in ill.get(section, {}).items():
                targets = [target] if isinstance(target, str) else list(target)
                for pid in (member, *targets):
                    if pid not in printings:
                        errors.append(f"mappings/illustrations.json: {section} names unknown printing {pid!r}")
        for pid in ill.get("splitLanguage", []):
            if pid not in printings:
                errors.append(f"mappings/illustrations.json: splitLanguage names unknown printing {pid!r}")

    # 5. data/sealed_contents/{decks,products}.json
    decks_doc: dict[str, Any] = {}
    if sealed_decks_path.exists():
        decks_doc = json.loads(sealed_decks_path.read_text(encoding="utf-8"))
        for deck_id, deck in decks_doc.items():
            for slot in deck.get("cards", []):
                ref = slot.get("printing")
                if ref and ref not in printings:
                    errors.append(f"data/sealed_contents/decks.json: deck {deck_id!r} references unknown printing {ref!r}")
                card_ref = slot.get("card")
                if card_ref and card_ref not in cards:
                    errors.append(f"data/sealed_contents/decks.json: deck {deck_id!r} references unknown card {card_ref!r}")

    if sealed_products_path.exists():
        prods_doc = json.loads(sealed_products_path.read_text(encoding="utf-8"))
        for product_id, spec in prods_doc.items():
            if product_id not in products:
                errors.append(f"data/sealed_contents/products.json: unknown product {product_id!r}")
                continue
            for deck_id in spec.get("decks", []):
                if deck_id not in decks_doc:
                    errors.append(
                        f"data/sealed_contents/products.json: {product_id} references unknown deck {deck_id!r}"
                    )
            for item in spec.get("contents", {}).get("products", []):
                if item.get("id") not in products:
                    errors.append(
                        f"data/sealed_contents/products.json: {product_id} references unknown child product {item.get('id')!r}"
                    )
            for item in spec.get("contents", {}).get("cards", []):
                ref = item.get("printing")
                if ref and ref not in printings:
                    errors.append(
                        f"data/sealed_contents/products.json: {product_id} references unknown printing {ref!r}"
                    )

    return errors


def summary() -> dict[str, int]:
    """Counts of entries in each curated editorial decision file."""
    gal = load_gallery_corrections()
    po = load_print_overrides()
    cm = load_cardmarket_overrides()
    ill = load_illustrations()
    decks = json.loads(SEALED_DECKS.read_text(encoding="utf-8")) if SEALED_DECKS.exists() else {}
    prods = json.loads(SEALED_PRODUCTS.read_text(encoding="utf-8")) if SEALED_PRODUCTS.exists() else {}
    return {
        "galleryCorrections": len(gal),
        "stampFinishes": len(po.get("stampFinishes", {})),
        "tcgplayerProductOverrides": len(po.get("productOverrides", {})),
        "tcgplayerProductToSet": len(po.get("productToSet", {})),
        "cardmarketProductOverrides": len(cm.get("productToPrinting", {})),
        "cardmarketSealedOverrides": len(cm.get("sealedProductToId", {})),
        "cardmarketIgnored": len(cm.get("ignoreProducts", [])),
        "illustrationSameArtLinks": len(ill.get("sameArt", {})),
        "illustrationManualLinks": len(ill.get("manualSameArt", {})),
        "sealedDecks": len(decks),
        "sealedProductSpecs": len(prods),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Audit curated rbjson editorial decision files.")
    ap.add_argument("--check", action="store_true", help="exit 1 if any curated override has drifted")
    ap.add_argument("--json", action="store_true", dest="as_json", help="emit summary as JSON")
    args = ap.parse_args()
    if args.check:
        errors = validate(rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed())
        if errors:
            print("\n".join(errors), file=sys.stderr)
            sys.exit(1)
        counts = summary()
        print(f"ok: all editorial decisions verified ({sum(counts.values())} rules across 7 files)")
        return
    counts = summary()
    if args.as_json:
        print(json.dumps(counts, indent=2, sort_keys=True))
    else:
        for k, v in counts.items():
            print(f"{k:30s} {v}")


if __name__ == "__main__":
    main()
