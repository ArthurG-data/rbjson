"""Shrink and regression loss guard comparing the dataset against a baseline git ref.

    uv run python tools/check_losses.py --since origin/main
    uv run python tools/check_losses.py --since v0.7.0 [--allow-loss METRIC ...]

Exits 1 if any tracked entity count or coverage count drops below the baseline, preventing
accidental data loss from broken upstream scrapes or importer bugs.
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from typing import Any

import changelog
import rbjson


def metrics(snapshot: dict[str, Any]) -> dict[str, int]:
    """Compute flat non-regression counts for a dataset snapshot."""
    sets = snapshot["sets"]
    cards = [c for body in snapshot["files"].values() for c in body["cards"]]
    printings = [p for c in cards for p in c["printings"]]
    products = [p for body in snapshot["sealed"].values() for p in body["products"]]
    oracles = {c.get("oracleId") or rbjson.oracle_id(c) for c in cards}

    out: dict[str, int] = {
        "sets": len(sets),
        "oracles": len(oracles),
        "cards": len(cards),
        "printings": len(printings),
        "cardsWithType": sum(1 for c in cards if c.get("type")),
        "cardsWithDomains": sum(1 for c in cards if c.get("domains")),
        "cardsWithText": sum(1 for c in cards if c.get("text")),
        "printingsWithImage": sum(1 for p in printings if p.get("image")),
        "printingsWithFinishes": sum(1 for p in printings if p.get("finishes")),
        "printingsWithTcgplayer": sum(
            1 for p in printings if p.get("identifiers", {}).get("tcgplayerProductIds")
        ),
        "printingsWithCardmarket": sum(
            1 for p in printings if p.get("identifiers", {}).get("cardmarketProductIds")
        ),
        "sealedProducts": len(products),
        "sealedComplete": sum(1 for p in products if p.get("contentsStatus") == "complete"),
        "sealedWithTcgplayer": sum(
            1 for p in products if p.get("identifiers", {}).get("tcgplayerProductIds")
        ),
        "sealedWithCardmarket": sum(
            1 for p in products if p.get("identifiers", {}).get("cardmarketProductIds")
        ),
        "errata": len(snapshot.get("errata", [])),
        "rulings": len(snapshot.get("rulings", [])),
    }
    by_lang = collections.Counter(rbjson.language(p) for p in printings)
    for lang, count in sorted(by_lang.items()):
        out[f"printings:{lang}"] = count
    return out


def losses(
    before: dict[str, int],
    after: dict[str, int],
    *,
    allow: set[str] | None = None,
) -> list[str]:
    """Return an error string for each metric present in ``before`` that dropped in ``after``."""
    allowed = allow or set()
    problems: list[str] = []
    for key in sorted(before):
        if key in allowed:
            continue
        prev = before[key]
        curr = after.get(key, 0)
        if curr < prev:
            problems.append(f"{key}: dropped from {prev:,} to {curr:,} ({curr - prev:+,})")
    return problems


def main() -> None:
    ap = argparse.ArgumentParser(description="Fail if dataset counts regress compared to a baseline git ref.")
    ap.add_argument("--since", metavar="REF", required=True, help="baseline git ref to compare against")
    ap.add_argument("--allow-loss", action="append", default=[], metavar="METRIC",
                    help="metric key explicitly allowed to decrease (repeatable)")
    ap.add_argument("--json", action="store_true", dest="as_json", help="print comparison as JSON")
    args = ap.parse_args()

    before_snap = changelog.load_snapshot_at(args.since)
    after_snap = changelog.load_current()
    before_m = metrics(before_snap)
    after_m = metrics(after_snap)
    problems = losses(before_m, after_m, allow=set(args.allow_loss))

    if args.as_json:
        print(json.dumps({"since": args.since, "before": before_m, "after": after_m, "losses": problems}, indent=2))
    if problems:
        print(f"check_losses: {len(problems)} regression(s) vs {args.since}:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        sys.exit(1)
    if not args.as_json:
        print(f"ok: no dataset regressions vs {args.since} ({len(before_m)} metrics checked)")


if __name__ == "__main__":
    main()
