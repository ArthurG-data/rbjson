"""Put Cardmarket's product and metacard ids on English printings and sealed products, from Cardmarket's public
Riftbound product lists (game 22).

    uv run python tools/import_cardmarket.py [--refresh]

Cardmarket's singles list (``products_singles_22.json``) has a name, an expansion and an ``idMetacard`` for each
single and no collector number. ``sets/sets.json`` names each core set's expansions in ``cardmarketExpansionIds``.

Matching rules (strictly deterministic, zero guessing):
1. Explicit verified overrides in ``mappings/cardmarket_overrides.json`` (e.g. Recruit DE/NX/ZN tokens, Ahri/Seraphine
   /Jarvan IV extra-variant disambiguation, verified promo multi-version pairs, Nexus Night stamped Runes, and
   expansion 6947 Metal Legends verified via Cardmarket's price guide).
2. Within each core set expansion: exact folded name (with comma-insensitive fallback for typos such as
   ``Lillia Fae Fawn`` -> ``Lillia, Fae Fawn``):
   - 1 product -> 1 card: goes on the card's base English printing.
   - N products == N unclaimed English printings across the matching card(s): Cardmarket creates ``idProduct``s in
     collector-number / variant order (base < ``a`` alt-art < overnumbered < ``*`` signed < ``SP`` promo, verified
     against Cardmarket's price guide with zero inversions across all core sets), so they pair 1-to-1 in order.
   - 2 products on a Rune card whose core expansion lists base + ``a`` alt-art (while stamped ``b``/``c`` Runes live
     in the set's promo expansion): pairs the 2 core products to ``(base, a)``.
3. Within mapped promotional expansions (``mappings/cardmarket_overrides.json``): remaining unambiguous 1-to-1 matches
   against unclaimed English printings in the expansion's target promo sets/prefixes (plus double-sided promo tokens).
4. Sealed products (``products_nonsingles_22.json``): matches English non-single SKUs (excluding non-English variants
   and ``RB Set`` complete-set bundles) onto ``data/sealed/*.json`` via explicit overrides and normalized SKU names.

Unmatched products and unmapped expansions go to ``review/cardmarket-22.json``.
"""
from __future__ import annotations

import argparse
import collections
import json
import re
from pathlib import Path

import cardmarket
import rbjson
from rbjson import fold

CACHE = rbjson.ROOT / ".cache" / "cardmarket"
REVIEW = rbjson.ROOT / "review" / "cardmarket-22.json"
OVERRIDES = rbjson.ROOT / "mappings" / "cardmarket_overrides.json"

_SUFFIX_RANK = {"": 0, "a": 1, "b": 2, "c": 3, "*": 9}
_NON_EN_SEALED = ("(french)", "(chinese", "(german)", "(korean)", "(japanese)")
_CASE_SUFFIX = re.compile(r"\bcase\s*\([^)]*\)", re.I)


def load_overrides(path: Path = OVERRIDES) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _fold_loose(name: str) -> str:
    return fold(name).replace(",", "")


def champions(files: dict[str, dict]) -> set[str]:
    """The folded names of the cards whose super types hold ``champion``."""
    return {fold(c["name"]) for body in files.values() for c in body["cards"] if "champion" in c.get("superTypes", [])}


def candidates(card: dict, champion_names: set[str]) -> set[str]:
    """The folded names Cardmarket may sell the card under."""
    names = {fold(card["name"])}
    if card.get("subtitle"):
        names.add(fold(f"{card['name']}, {card['subtitle']}"))
    if card.get("type") == "legend":
        names |= {fold(f"{tag}, {card['name']}") for tag in card.get("tags", []) if fold(tag) in champion_names}
    return names


def base_printing(card: dict) -> dict | None:
    """The card's English printing that carries the id: the one without a suffix, else the only English one."""
    english = [p for p in card["printings"] if rbjson.language(p) == "en"]
    plain = [p for p in english if not p.get("suffix")]
    return plain[0] if plain else english[0] if len(english) == 1 else None


def _variant_sort_key(printing: dict) -> tuple:
    """Order English printings of one card name in Cardmarket's version order:
    base < alt-art (a) < overnumbered < signed (*) < SP promo."""
    pid = printing["id"]
    core = pid.split("-", 1)[1]
    is_sp = core.startswith("SP") or (len(core) >= 5 and core[3:5] == "SP")
    suffix = printing.get("suffix", "")
    return (is_sp, printing.get("collectorNumber", 0), _SUFFIX_RANK.get(suffix, 5), printing.get("variant", ""), pid)


def _attach(printing: dict, product: cardmarket.Product) -> None:
    ids = printing.setdefault("identifiers", {})
    ids["cardmarketProductIds"] = [product.product_id]
    if product.metacard_id is not None:
        ids["cardmarketMetacardId"] = product.metacard_id


def _card_prefix(card_number: str) -> str:
    rest = card_number.split("-", 1)[1]
    return rest[:3] if len(rest) >= 3 and rest[:3].isalpha() and not rest.startswith("SP") else "OTHER"


def _sealed_key(set_name: str, text: str) -> str:
    """Normalize a sealed product name (from either rbjson or Cardmarket) for deterministic matching."""
    s = _CASE_SUFFIX.sub("Booster Display Case", text.strip())
    s = s.replace("Booster Box", "Booster Display")
    s = s.replace("Nexus Night Promo Booster", "Nexus Night Promo Pack")
    s = re.sub(r"\bSleeved Booster\b(?!\s*Pack)", "Sleeved Booster Pack", s, flags=re.I)
    s = re.sub(r"\bBooster\b(?!\s*(?:Display|Pack|Box))", "Booster Pack", s, flags=re.I)
    s = re.sub(r"\bVault\b(?!\s*Bundle)", "Vault Bundle", s, flags=re.I)
    s = re.sub(r"\bProving Grounds\b(?!\s*Box\s*Set)", "Proving Grounds Box Set", s, flags=re.I)
    # Put champion/showdown deck names into canonical "<set> <deck name>" order
    tokens = rbjson.slug(s).split("-")
    set_tokens = rbjson.slug(set_name).split("-")
    # Strip leading set name (for "Origins: Proving Grounds", strip only "Origins" so "Proving Grounds" matches)
    if ":" in set_name:
        parent_tokens = rbjson.slug(set_name.split(":", 1)[0]).split("-")
        if tokens[:len(parent_tokens)] == parent_tokens:
            tokens = tokens[len(parent_tokens):]
    elif tokens[:len(set_tokens)] == set_tokens:
        tokens = tokens[len(set_tokens):]
    # Canonicalize "jinx champion deck" <-> "champion deck jinx"
    if len(tokens) >= 3 and tokens[-2:] == ["champion", "deck"]:
        tokens = ["champion", "deck", *tokens[:-2]]
    if len(tokens) >= 3 and tokens[-2:] == ["showdown", "decks"]:
        tokens = ["showdown", "decks", *tokens[:-2]]
    return "-".join(tokens)


def apply_sealed(sealed: dict[str, dict], sets: list[dict], nonsingles: list[cardmarket.Product],
                 overrides: dict | None = None) -> dict:
    """Match Cardmarket non-single products onto ``sealed`` in place; returns review list and counts."""
    overrides = overrides or {}
    for body in sealed.values():
        for p in body["products"]:
            p.get("identifiers", {}).pop("cardmarketProductIds", None)

    by_id = {p["id"]: p for body in sealed.values() for p in body["products"]}
    set_en_name = {
        s["id"]: next((r["name"] for r in s.get("releases", []) if r.get("language", "en") == "en"), s["id"])
        for s in sets
    }
    exp_to_set: dict[int, str] = {e: s["id"] for s in sets for e in s.get("cardmarketExpansionIds", [])}
    for exp_str, sid in overrides.get("sealedExpansions", {}).items():
        exp_to_set[int(exp_str)] = sid

    claimed_products: set[int] = set()
    claimed_sealed: set[str] = set()
    matched = 0
    unmatched: list[dict] = []

    # 1. Explicit overrides (e.g. cross-expansion SKUs like Bulk Runes Box or Arcane Box Set)
    explicit = overrides.get("sealedProductToId", {})
    for prod in sorted(nonsingles, key=lambda r: r.product_id):
        target = explicit.get(str(prod.product_id))
        if target and target in by_id and target not in claimed_sealed:
            by_id[target].setdefault("identifiers", {})["cardmarketProductIds"] = [prod.product_id]
            claimed_products.add(prod.product_id)
            claimed_sealed.add(target)
            matched += 1

    # 2. Normalized SKU name matching within each set's expansion(s)
    by_set_key: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
    for stem, body in sealed.items():
        sname = set_en_name.get(stem, stem)
        for p in body["products"]:
            if p["id"] not in claimed_sealed:
                by_set_key[(stem, _sealed_key(sname, p["name"]))].append(p)

    for prod in sorted(nonsingles, key=lambda r: r.product_id):
        if prod.product_id in claimed_products:
            continue
        if prod.category_name == "RB Set":
            continue
        low_name = prod.name.casefold()
        if any(tok in low_name for tok in _NON_EN_SEALED):
            continue
        sid = exp_to_set.get(prod.expansion_id)
        if sid is None:
            continue
        key = _sealed_key(set_en_name.get(sid, sid), prod.name)
        hits = [p for p in by_set_key.get((sid, key), []) if p["id"] not in claimed_sealed]
        if len(hits) == 1:
            hits[0].setdefault("identifiers", {})["cardmarketProductIds"] = [prod.product_id]
            claimed_products.add(prod.product_id)
            claimed_sealed.add(hits[0]["id"])
            matched += 1
        else:
            unmatched.append({"set": sid, "expansionId": prod.expansion_id, "productId": prod.product_id,
                              "category": prod.category_name, "name": prod.name})

    total_sealed = len(by_id)
    return {
        "unmatched": unmatched,
        "counts": {"sealed_matched": matched, "sealed_total": total_sealed, "sealed_unmatched": len(unmatched)},
    }


def apply(files: dict[str, dict], sets: list[dict], products: list[cardmarket.Product], *,
          overrides: dict | None = None, sealed: dict[str, dict] | None = None,
          nonsingles: list[cardmarket.Product] | None = None) -> dict:
    """Write Cardmarket product and metacard ids into ``files`` (and ``sealed`` when given) in place; returns the
    review document and counts."""
    overrides = overrides or {}
    for body in files.values():
        for card in body["cards"]:
            for p in card["printings"]:
                ids = p.get("identifiers", {})
                ids.pop("cardmarketProductIds", None)
                ids.pop("cardmarketMetacardId", None)

    all_en = {p["id"]: (stem, card, p)
              for stem, body in files.items() for card in body["cards"] for p in card["printings"]
              if rbjson.language(p) == "en"}
    champion_names = champions(files)
    claimed_core = {e for s in sets for e in s.get("cardmarketExpansionIds", [])}
    promo_cfg = {int(k): v for k, v in overrides.get("promoExpansions", {}).items()}
    claimed_all = claimed_core | set(promo_cfg)
    ignored = set(overrides.get("ignoreProducts", []))

    review: dict = {"ambiguous_name": [], "no_print": [], "promo_unmatched": [], "promo_expansions": []}
    counts: collections.Counter = collections.Counter()
    per_set: dict[str, collections.Counter] = {}

    used_products: set[int] = set(ignored)
    used_printings: set[str] = set()

    # 1. Explicit verified productId -> printingId overrides
    explicit = overrides.get("productToPrinting", {})
    by_pid = {p.product_id: p for p in products}
    for cm_id_str, printing_id in sorted(explicit.items(), key=lambda kv: int(kv[0])):
        cm_id = int(cm_id_str)
        prod = by_pid.get(cm_id)
        entry = all_en.get(printing_id)
        if prod is None or entry is None or cm_id in used_products or printing_id in used_printings:
            continue
        stem, _, printing = entry
        _attach(printing, prod)
        used_products.add(cm_id)
        used_printings.add(printing_id)
        per_set.setdefault(stem, collections.Counter())["matched"] += 1

    # 2. Core sets (claimed via sets.json cardmarketExpansionIds)
    for s in sets:
        sid = s["id"]
        if sid not in files or not s.get("cardmarketExpansionIds"):
            continue
        tally = per_set.setdefault(sid, collections.Counter())
        by_name: dict[str, list[dict]] = collections.defaultdict(list)
        by_loose: dict[str, list[dict]] = collections.defaultdict(list)
        for card in files[sid]["cards"]:
            for name in candidates(card, champion_names):
                by_name[name].append(card)
                by_loose[_fold_loose(name)].append(card)

        sold_all = [p for p in products if p.expansion_id in s["cardmarketExpansionIds"]]
        sold = [p for p in sold_all if p.product_id not in used_products]
        of_name: dict[str, list[cardmarket.Product]] = collections.defaultdict(list)
        for p in sorted(sold, key=lambda x: x.product_id):
            of_name[fold(p.name)].append(p)

        wins_single: dict[str, list[cardmarket.Product]] = collections.defaultdict(list)
        for name, group in sorted(of_name.items()):
            cards = list({c["number"]: c for c in (by_name.get(name) or by_loose.get(_fold_loose(name), []))}.values())
            if not cards:
                review["no_print"].append({"set": sid, "name": group[0].name,
                                           "products": [p.product_id for p in group]})
                tally["no_print"] += len(group)
                continue
            if len(cards) == 1 and len(group) == 1:
                wins_single[cards[0]["number"]].append(group[0])
                continue
            # Multi-version disambiguation: unclaimed English printings across matching card(s)
            en_prints = sorted(
                [p for c in cards for p in c["printings"]
                 if rbjson.language(p) == "en" and p["id"] not in used_printings],
                key=_variant_sort_key,
            )
            if len(group) == len(en_prints) and len(group) > 1:
                for prod, printing in zip(group, en_prints, strict=True):
                    _attach(printing, prod)
                    used_products.add(prod.product_id)
                    used_printings.add(printing["id"])
                    tally["matched"] += 1
                continue
            # Core Rune pair: base + alt-art (a) live in core expansion, while b/c live in promo expansion
            if len(cards) == 1 and cards[0].get("type") == "rune" and len(group) == 2:
                base_a = [p for p in en_prints if p.get("suffix", "") in ("", "a")]
                if len(base_a) == 2:
                    for prod, printing in zip(group, base_a, strict=True):
                        _attach(printing, prod)
                        used_products.add(prod.product_id)
                        used_printings.add(printing["id"])
                        tally["matched"] += 1
                    continue
            review["ambiguous_name"].append({"set": sid, "name": group[0].name,
                                             "products": [p.product_id for p in group],
                                             "prints": [c["number"] for c in cards]})
            tally["ambiguous"] += len(group)

        by_number = {c["number"]: c for c in files[sid]["cards"]}
        for number, won in sorted(wins_single.items()):
            printing = base_printing(by_number[number])
            if len(won) == 1 and printing is not None and printing["id"] not in used_printings:
                _attach(printing, won[0])
                used_products.add(won[0].product_id)
                used_printings.add(printing["id"])
                tally["matched"] += 1
                continue
            review["ambiguous_name"].append({"set": sid, "name": ", ".join(p.name for p in won),
                                             "products": [p.product_id for p in won], "prints": [number]})
            tally["ambiguous"] += len(won)
        tally["products"] = len(sold_all)

    # 3. Mapped promo expansions (6322, 6483, 6567, 6588, 6921, 6947)
    for exp_id, cfg in sorted(promo_cfg.items()):
        target_sets = set(cfg.get("sets", []))
        target_prefixes = set(cfg.get("prefixes", []))
        # Candidate unclaimed non-metal English printings in the promo scope (+ double-sided tokens of base prefix sets)
        scoped: list[tuple[str, dict, dict]] = []
        for stem, card, p in all_en.values():
            if p["id"] in used_printings:
                continue
            if stem in target_sets and _card_prefix(card["number"]) in target_prefixes and not p.get("variant", "").startswith("metal-"):
                scoped.append((stem, card, p))
            elif stem in target_prefixes and "//" in card["name"]:
                scoped.append((stem, card, p))

        promo_by_loose: dict[str, list[tuple[str, dict, dict]]] = collections.defaultdict(list)
        for item in scoped:
            _, card, _ = item
            for nm in candidates(card, champion_names):
                promo_by_loose[_fold_loose(nm)].append(item)

        sold = [p for p in sorted(products, key=lambda x: x.product_id)
                if p.expansion_id == exp_id and p.product_id not in used_products]
        promo_of_name: dict[str, list[cardmarket.Product]] = collections.defaultdict(list)
        for p in sold:
            promo_of_name[_fold_loose(p.name)].append(p)

        for nm, group in sorted(promo_of_name.items()):
            cands = list({p["id"]: (stem, card, p) for stem, card, p in promo_by_loose.get(nm, [])}.values())
            if len(group) == 1 and len(cands) == 1:
                stem, _, printing = cands[0]
                _attach(printing, group[0])
                used_products.add(group[0].product_id)
                used_printings.add(printing["id"])
                per_set.setdefault(stem, collections.Counter())["matched"] += 1
            else:
                review["promo_unmatched"].append({
                    "expansionId": exp_id,
                    "name": group[0].name,
                    "products": [p.product_id for p in group],
                    "candidates": sorted(p["id"] for _, _, p in cands),
                })

    # Tally per-set English coverage across every set that has cards
    for s in sets:
        sid = s["id"]
        if sid not in files:
            continue
        english = [p for c in files[sid]["cards"] for p in c["printings"] if rbjson.language(p) == "en"]
        if sid in per_set or s.get("cardmarketExpansionIds") or any(p.get("identifiers", {}).get("cardmarketProductIds") for p in english):
            tally = per_set.setdefault(sid, collections.Counter())
            tally["english"] = len(english)
            tally["with_id"] = sum(1 for p in english if p.get("identifiers", {}).get("cardmarketProductIds"))

    for expansion, n in sorted(collections.Counter(p.expansion_id for p in products if p.expansion_id not in claimed_all).items()):
        review["promo_expansions"].append({"expansionId": expansion, "products": n})
    for tally in per_set.values():
        counts.update(tally)

    if sealed is not None and nonsingles is not None:
        sealed_res = apply_sealed(sealed, sets, nonsingles, overrides)
        review["sealed_unmatched"] = sealed_res["unmatched"]
        counts.update(sealed_res["counts"])

    return {"review": review, "counts": dict(counts), "per_set": {k: dict(v) for k, v in per_set.items()}}


def summary(result: dict) -> str:
    def line(label: str, c: dict) -> str:
        share = 100 * c.get("with_id", 0) / c["english"] if c.get("english") else 0
        return (f"{label}: products={c.get('products', 0)} matched={c.get('matched', 0)} "
                f"ambiguous={c.get('ambiguous', 0)} no_print={c.get('no_print', 0)} "
                f"english printings with an id={c.get('with_id', 0)}/{c.get('english', 0)} ({share:.1f}%)")
    lines = [line(k, v) for k, v in result["per_set"].items()] + [line("all", result["counts"])]
    if "sealed_total" in result["counts"]:
        sm = result["counts"].get("sealed_matched", 0)
        st = result["counts"].get("sealed_total", 0)
        su = result["counts"].get("sealed_unmatched", 0)
        lines.append(f"sealed: matched={sm}/{st} ({100 * sm / st if st else 0:.1f}%) unmatched_en={su}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="fetch Cardmarket's list again instead of reading .cache/cardmarket")
    args = ap.parse_args()
    sets, files, sealed = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed()
    overrides = load_overrides()
    result = apply(
        files,
        sets,
        cardmarket.singles(CACHE, args.refresh),
        overrides=overrides,
        sealed=sealed,
        nonsingles=cardmarket.nonsingles(CACHE, args.refresh),
    )
    for stem, body in files.items():
        rbjson.dump(rbjson.CARDS / f"{stem}.json", body)
    for stem, body in sealed.items():
        rbjson.dump(rbjson.SEALED / f"{stem}.json", body)
    rbjson.dump(REVIEW, result["review"])
    print(summary(result))


if __name__ == "__main__":
    main()
