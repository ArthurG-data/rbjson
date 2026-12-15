"""Upstream source provenance (sources.json) and release meta.sources builder.

    uv run python tools/sources.py              # update sources.json from committed data
    uv run python tools/sources.py --check      # exit 1 if sources.json is invalid or out of sync

Records every upstream snapshot that feeds rbjson (Riot Card Gallery en-us/ko-kr/zh-cn, Riot Rules Hub,
TCGCSV category 89, and Cardmarket S3 idGame=22) with canonical URLs, snapshot dates, and exact dataset counts.
build.py stamps a compact summary of sources.json into meta.sources on release files.
"""
from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

import rbjson

SOURCES = rbjson.ROOT / "sources.json"
SCHEMA = rbjson.SCHEMAS / "sources.schema.json"

SOURCE_SPECS: dict[str, dict[str, str]] = {
    "riot-gallery-en-us": {
        "name": "Riot Riftbound Card Gallery (English)",
        "url": "https://playriftbound.com/en-us/card-gallery/",
        "notes": "Official Next.js card gallery JSON (en-us); canonical source for English cards, text, stats, art, and artists.",
    },
    "riot-gallery-ko-kr": {
        "name": "Riot Riftbound Card Gallery (Korean)",
        "url": "https://playriftbound.com/ko-kr/card-gallery/",
        "notes": "Official Next.js card gallery JSON (ko-kr); localized Korean printings with distinct card images and Korean card text.",
    },
    "riot-gallery-zh-cn": {
        "name": "Riot Riftbound Card Gallery (Simplified Chinese)",
        "url": "https://playriftbound.com/zh-cn/card-gallery/",
        "notes": "Official Next.js card gallery JSON (zh-cn); localized Simplified Chinese printings and card text across all gallery sets.",
    },
    "riot-rules-hub": {
        "name": "Riot Riftbound Rules Hub & Patch Notes",
        "url": "https://playriftbound.com/en-us/rules-hub/",
        "notes": "Official Core Rules, Tournament Rules, card errata, and Rules FAQ & Clarifications.",
    },
    "tcgcsv-89": {
        "name": "TCGCSV (TCGplayer Category 89 — Riftbound)",
        "url": "https://tcgcsv.com/tcgplayer/89/groups",
        "notes": "TCGplayer catalog mirror for Riftbound singles, finishes, minted promos/runes/tokens, and sealed products.",
    },
    "cardmarket-22": {
        "name": "Cardmarket Product Catalog (idGame=22 — Riftbound)",
        "url": "https://downloads.s3.cardmarket.com/productCatalog/productList/products_singles_22.json",
        "notes": "Cardmarket public S3 singles (products_singles_22.json) and non-singles (products_nonsingles_22.json) catalogs.",
    },
}


def compute_counts(
    sets: list[dict[str, Any]],
    files: dict[str, dict[str, Any]],
    sealed: dict[str, dict[str, Any]],
    rules: dict[str, Any] | None = None,
) -> dict[str, dict[str, int]]:
    """Compute exact per-source record counts from the committed dataset."""
    printings_by_set: list[tuple[str, dict[str, Any]]] = [
        (sid, p)
        for sid, body in files.items()
        for c in body["cards"]
        for p in c["printings"]
    ]
    products = [p for body in sealed.values() for p in body["products"]]

    def _gallery_counts(lang: str) -> dict[str, int]:
        matched = [(sid, p) for sid, p in printings_by_set if p["source"] == "riot-gallery" and rbjson.language(p) == lang]
        return {
            "printings": len(matched),
            "sets": len({sid for sid, _ in matched}),
        }

    tcg_groups = {gid for s in sets for gid in s.get("tcgplayerGroupIds", [])}
    cm_expansions = {eid for s in sets for eid in s.get("cardmarketExpansionIds", [])}

    counts: dict[str, dict[str, int]] = {
        "riot-gallery-en-us": _gallery_counts("en"),
        "riot-gallery-ko-kr": _gallery_counts("ko"),
        "riot-gallery-zh-cn": _gallery_counts("zh-cn"),
        "tcgcsv-89": {
            "groups": len(tcg_groups),
            "singles": sum(1 for _, p in printings_by_set if p.get("identifiers", {}).get("tcgplayerProductIds")),
            "mintedPrintings": sum(1 for _, p in printings_by_set if p["source"] == "tcgplayer"),
            "sealed": sum(1 for p in products if p.get("identifiers", {}).get("tcgplayerProductIds")),
        },
        "cardmarket-22": {
            "expansions": len(cm_expansions),
            "singles": sum(1 for _, p in printings_by_set if p.get("identifiers", {}).get("cardmarketProductIds")),
            "sealed": sum(1 for p in products if p.get("identifiers", {}).get("cardmarketProductIds")),
        },
    }
    if rules is not None:
        counts["riot-rules-hub"] = {
            "documents": len(rules.get("rules", {}).get("documents", [])),
            "keywords": len(rules.get("rules", {}).get("keywords", [])),
            "errata": len(rules.get("errata", {}).get("entries", [])),
            "rulings": len(rules.get("rulings", {}).get("rulings", [])),
        }
    return counts


def build(
    sets: list[dict[str, Any]],
    files: dict[str, dict[str, Any]],
    sealed: dict[str, dict[str, Any]],
    rules: dict[str, Any] | None = None,
    *,
    existing: dict[str, Any] | None = None,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Construct sources.json deterministically, preserving fetchedAt when counts are unchanged."""
    default_date = as_of or datetime.datetime.now(datetime.UTC).date().isoformat()
    rules_date = (rules or {}).get("rules", {}).get("fetchedThrough") or default_date
    prev_sources = (existing or {}).get("sources", {})
    counts_by_id = compute_counts(sets, files, sealed, rules)

    out_sources: dict[str, dict[str, Any]] = {}
    for sid in sorted(counts_by_id):
        spec = SOURCE_SPECS[sid]
        counts = counts_by_id[sid]
        prev = prev_sources.get(sid, {})
        if sid == "riot-rules-hub":
            fetched = rules_date
        elif prev.get("counts") == counts and prev.get("fetchedAt"):
            fetched = str(prev["fetchedAt"])
        else:
            fetched = default_date
        entry: dict[str, Any] = {
            "name": spec["name"],
            "url": spec["url"],
            "fetchedAt": fetched,
            "counts": counts,
        }
        if prev.get("version"):
            entry["version"] = str(prev["version"])
        if spec.get("notes"):
            entry["notes"] = spec["notes"]
        out_sources[sid] = entry

    return {"schemaVersion": 1, "sources": out_sources}


def load(path: Path = SOURCES) -> dict[str, Any] | None:
    """Read sources.json if present."""
    if not path.exists():
        return None
    return dict(json.loads(path.read_text(encoding="utf-8")))


def meta_summary(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Compact provenance dictionary embedded as meta.sources in release files."""
    out: dict[str, dict[str, Any]] = {}
    for sid, src in sorted(doc.get("sources", {}).items()):
        out[sid] = {
            "url": src["url"],
            "fetchedAt": src["fetchedAt"],
            "counts": src["counts"],
        }
    return out


def validate(
    doc: dict[str, Any] | None,
    sets: list[dict[str, Any]] | None = None,
    files: dict[str, dict[str, Any]] | None = None,
    sealed: dict[str, dict[str, Any]] | None = None,
    rules: dict[str, Any] | None = None,
) -> list[str]:
    """Validate sources.json against schema/sources.schema.json and live dataset counts."""
    if doc is None:
        return ["sources.json is missing: run tools/sources.py"]
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    errors = [f"sources.json: {e.json_path}: {e.message}" for e in validator.iter_errors(doc)]
    if errors:
        return errors
    if sets is not None and files is not None and sealed is not None:
        expected = compute_counts(sets, files, sealed, rules)
        actual_sources = doc.get("sources", {})
        for sid, exp_counts in sorted(expected.items()):
            if sid not in actual_sources:
                errors.append(f"sources.json: missing source {sid!r}; run tools/sources.py")
            elif actual_sources[sid].get("counts") != exp_counts:
                errors.append(
                    f"sources.json: source {sid!r} counts {actual_sources[sid].get('counts')!r} "
                    f"do not match data {exp_counts!r}; run tools/sources.py"
                )
    return errors


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate or check sources.json upstream provenance.")
    ap.add_argument("--check", action="store_true", help="exit 1 if sources.json is invalid or stale")
    ap.add_argument("--date", type=datetime.date.fromisoformat, help="override snapshot date for new/changed sources")
    args = ap.parse_args()

    sets, files, sealed, rules = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed(), rbjson.load_rules()
    if args.check:
        errors = validate(load(), sets, files, sealed, rules)
        if errors:
            print("\n".join(errors), file=sys.stderr)
            sys.exit(1)
        print("ok: sources.json matches schema and dataset counts")
        return

    existing = load()
    as_of = args.date.isoformat() if args.date else None
    doc = build(sets, files, sealed, rules, existing=existing, as_of=as_of)
    errors = validate(doc, sets, files, sealed, rules)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        sys.exit(1)
    SOURCES.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"sources.json: written ({len(doc['sources'])} sources)")


if __name__ == "__main__":
    main()
