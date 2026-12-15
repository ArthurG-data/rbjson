"""Enrich data/sealed/<set>.json with verified counts, preconstructed decklists, and accessories.

    uv run python tools/enrich_sealed.py

Reads the curated decklists in ``data/sealed_contents/decks.json`` and product specs in
``data/sealed_contents/products.json``, combines them with standard Riftbound distributor packaging rules
(24-pack booster displays, 6-box booster display cases, 3-pack sleeved art bundles, 4-deck displays,
12-box vault bundle cases, 6-box Proving Grounds / Bulk Runes cases, 14-card booster packs, 3-card
Nexus Night promo packs), and stamps ``contents`` + ``contentsStatus`` on ``data/sealed/*.json``.

Idempotent and deterministic: re-running after ``tools/import_sealed.py`` always produces identical output.
"""
from __future__ import annotations

import collections
import json
import re
from pathlib import Path

import rbjson

CONTENTS_DIR = rbjson.ROOT / "data" / "sealed_contents"
DECKS_FILE = CONTENTS_DIR / "decks.json"
PRODUCTS_FILE = CONTENTS_DIR / "products.json"

_SET_OF_RE = re.compile(r"(?:\[|\()set of (\d+)(?:\]|\))", re.I)


def load_curated(contents_dir: Path = CONTENTS_DIR) -> tuple[dict, dict]:
    decks = json.loads((contents_dir / "decks.json").read_text(encoding="utf-8"))
    products = json.loads((contents_dir / "products.json").read_text(encoding="utf-8"))
    return decks, products


def _merge_decks(deck_keys: list[str], decks: dict) -> list[dict]:
    totals: collections.Counter[str] = collections.Counter()
    for key in deck_keys:
        if key not in decks:
            raise KeyError(f"Unknown deck key {key!r} in products.json")
        for row in decks[key]["cards"]:
            totals[row["printing"]] += row["count"]
    return [{"printing": pid, "count": cnt} for pid, cnt in sorted(totals.items())]


def _apply_standard_rule(product: dict) -> bool:
    """Apply standard UVS/Riot packaging counts to a single sealed product. Returns True if enriched."""
    cat = product["category"]
    name = product["name"]
    set_id = product["set"]
    contents = product["contents"]

    if cat in ("booster_pack", "sleeved_booster_pack"):
        product["contents"] = {
            "pool": [{"set": set_id, "count": 14, "description": "14 game cards per booster pack"}],
            "other": [{"kind": "insert", "description": "Informational insert", "count": 1}],
        }
        product["contentsStatus"] = "complete"
        return True

    if cat == "promo_pack" and "nexus night" in name.casefold():
        product["contents"] = {
            "pool": [{"set": "OPP", "count": 3, "description": f"3 Nexus Night promo cards ({set_id} season pool)"}],
        }
        product["contentsStatus"] = "partial"
        return True

    if cat == "booster_box" and len(contents.get("sealed", [])) == 1:
        contents["sealed"][0]["count"] = 24
        product["contentsStatus"] = "complete"
        return True

    if cat == "display" and len(contents.get("sealed", [])) == 1:
        m = _SET_OF_RE.search(name)
        if m:
            contents["sealed"][0]["count"] = int(m.group(1))
            product["contentsStatus"] = "complete"
            return True
        if "champion deck" in name.casefold() or "showdown decks" in name.casefold():
            contents["sealed"][0]["count"] = 4
            product["contentsStatus"] = "complete"
            return True

    if cat == "case" and len(contents.get("sealed", [])) == 1:
        held = contents["sealed"][0]["product"]
        if held.endswith("-booster-display"):
            contents["sealed"][0]["count"] = 6
        elif held.endswith("-vault-bundle"):
            contents["sealed"][0]["count"] = 12
        elif held in ("origins-proving-grounds-box-set", "riftbound-bulk-runes"):
            contents["sealed"][0]["count"] = 6
        else:
            return False
        product["contentsStatus"] = "complete"
        return True

    return False


def enrich(sealed: dict[str, dict], decks: dict, curated: dict) -> dict[str, int]:
    """Enrich ``sealed`` in place. Returns counts of status transitions."""
    by_id = {p["id"]: p for body in sealed.values() for p in body["products"]}
    unknown_curated = sorted(set(curated) - set(by_id))
    if unknown_curated:
        raise ValueError(f"products.json names sealed products that do not exist: {unknown_curated}")

    for pid, product in sorted(by_id.items()):
        if pid in curated:
            spec = curated[pid]
            new_contents: dict = {}
            if spec.get("sealed"):
                new_contents["sealed"] = sorted(
                    [{"product": r["product"], "count": r["count"]} for r in spec["sealed"]],
                    key=lambda r: r["product"],
                )
            card_totals: collections.Counter[str] = collections.Counter()
            if spec.get("decks"):
                for row in _merge_decks(spec["decks"], decks):
                    card_totals[row["printing"]] += row["count"]
            for row in spec.get("cards", []):
                card_totals[row["printing"]] += row["count"]
            if card_totals:
                new_contents["cards"] = [
                    {"printing": p, "count": c} for p, c in sorted(card_totals.items())
                ]
            if spec.get("pool"):
                new_contents["pool"] = [dict(r) for r in spec["pool"]]
            if spec.get("other"):
                new_contents["other"] = [dict(r) for r in spec["other"]]
            product["contents"] = new_contents
            product["contentsStatus"] = spec["contentsStatus"]
            for src in spec.get("sources", []):
                if src not in product["sources"]:
                    product["sources"].append(src)
        else:
            _apply_standard_rule(product)

    counts = collections.Counter(p["contentsStatus"] for p in by_id.values())
    return dict(sorted(counts.items()))


def main() -> None:
    sealed = rbjson.load_sealed()
    decks, curated = load_curated()
    counts = enrich(sealed, decks, curated)
    for set_id, body in sorted(sealed.items()):
        rbjson.dump(rbjson.SEALED / f"{set_id}.json", body)
    total = sum(counts.values())
    complete = counts.get("complete", 0)
    print(f"enriched {total} sealed products: {counts} ({complete}/{total} = {100 * complete / total:.1f}% complete)")


if __name__ == "__main__":
    main()
