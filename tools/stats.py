"""Dataset quality & coverage dashboard for rbjson.

    uv run python tools/stats.py              # human-readable terminal summary
    uv run python tools/stats.py --json       # machine-readable JSON report
    uv run python tools/stats.py --markdown   # GitHub-flavored markdown (e.g. $GITHUB_STEP_SUMMARY)
"""
from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

import illustrations
import legality
import rbjson


def _pct(count: int, total: int) -> dict:
    return {"count": count, "total": total, "pct": round(100.0 * count / total, 1) if total else 0.0}


def _review_counts(review_dir: Path = rbjson.ROOT / "review") -> dict[str, int]:
    out: dict[str, int] = {}
    if not review_dir.exists():
        return out
    for path in sorted(review_dir.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            out[path.name] = len(data)
        elif isinstance(data, dict):
            # Sum list values across review queue buckets (e.g. unmatched, unmatched_groups, ambiguous)
            total = 0
            for v in data.values():
                if isinstance(v, list):
                    total += len(v)
                elif isinstance(v, dict):
                    total += sum(len(x) for x in v.values() if isinstance(x, list))
            out[path.name] = total
    return out


def collect(
    sets: list[dict] | None = None,
    files: dict[str, dict] | None = None,
    sealed: dict[str, dict] | None = None,
) -> dict:
    """Compute overall and per-set quality metrics across the entire rbjson dataset."""
    sets = rbjson.load_sets() if sets is None else sets
    files = rbjson.load_cards() if files is None else files
    sealed = rbjson.load_sealed() if sealed is None else sealed

    cards = [c for b in files.values() for c in b["cards"]]
    printings = [p for c in cards for p in c["printings"]]
    en_printings = [p for p in printings if rbjson.language(p) == "en"]
    oracles = {c.get("oracleId") or rbjson.oracle_id(c) for c in cards}
    products = [p for b in sealed.values() for p in b["products"]]

    ill_clusters = illustrations.clusters(files)
    multi_en_clusters = sum(
        1 for v in ill_clusters.values()
        if sum(1 for p in v["printings"] if rbjson.language(p) == "en") > 1
    )

    # Companion sources
    rules_bundle = rbjson.load_rules() or {}
    rules = rules_bundle.get("rules")
    errata = rules_bundle.get("errata")
    rulings = rules_bundle.get("rulings")
    translations = rbjson.load_translations()
    leg_pair = legality.load()

    trans_oracles = (translations or {}).get("oracles", {})
    ko_oracles = sum(1 for v in trans_oracles.values() if "ko" in v.get("names", {}))
    zh_oracles = sum(1 for v in trans_oracles.values() if "zh-cn" in v.get("names", {}))

    legality_summary: dict[str, dict[str, int]] = {}
    tournament_legal_oracles = 0
    if leg_pair is not None:
        formats_doc, events_doc = leg_pair
        oracle_leg, _, _ = legality.compute_legalities(sets, files, formats_doc, events_doc, legality.default_as_of())
        tournament_legal_oracles = sum(1 for ok, _ in oracle_leg.values() if ok)
        fmt_counts: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
        for _, statuses in oracle_leg.values():
            for fmt_id, status in statuses.items():
                fmt_counts[fmt_id][status] += 1
        legality_summary = {fmt_id: dict(sorted(cnt.items())) for fmt_id, cnt in sorted(fmt_counts.items())}

    # Sealed breakdown
    sealed_by_status = collections.Counter(p["contentsStatus"] for p in products)
    sealed_by_cat = collections.Counter(p["category"] for p in products)
    products_with_cards = [p for p in products if p["contents"].get("cards")]
    total_decklist_cards = sum(
        sum(r.get("count", 1) for r in p["contents"]["cards"])
        for p in products_with_cards
        if p["category"] == "starter_deck"
    )

    # Coverage metrics
    dfcs = [c for c in cards if c.get("layout") == "double_faced_token"]
    coverage = {
        "cardType": _pct(sum(1 for c in cards if c.get("type")), len(cards)),
        "cardDomains": _pct(sum(1 for c in cards if c.get("domains")), len(cards)),
        "cardText": _pct(sum(1 for c in cards if c.get("text")), len(cards)),
        "cardKeywords": _pct(sum(1 for c in cards if c.get("keywords")), len(cards)),
        "cardLayout": _pct(sum(1 for c in cards if c.get("layout")), len(cards)),
        "dfcFaces": _pct(sum(1 for c in dfcs if len(c.get("faces", [])) == 2), len(dfcs)),
        "printingFinishes": _pct(sum(1 for p in printings if p.get("finishes")), len(printings)),
        "printingFinishesInferred": _pct(sum(1 for p in printings if p.get("finishesInferred")), len(printings)),
        "printingArtist": _pct(sum(1 for p in printings if p.get("artists")), len(printings)),
        "printingArtistEn": _pct(sum(1 for p in en_printings if p.get("artists")), len(en_printings)),
        "printingImage": _pct(sum(1 for p in printings if p.get("image")), len(printings)),
        "printingImageOfficial": _pct(sum(1 for p in printings if p.get("imageStatus") == "official"), len(printings)),
        "printingImageHighresScan": _pct(
            sum(1 for p in printings if p.get("imageStatus") == "highres_scan"), len(printings)
        ),
        "printingImageMissing": _pct(sum(1 for p in printings if not p.get("image")), len(printings)),
        "tcgplayerSinglesEn": _pct(
            sum(1 for p in en_printings if p["identifiers"].get("tcgplayerProductIds")), len(en_printings)
        ),
        "cardmarketSinglesEn": _pct(
            sum(1 for p in en_printings if p["identifiers"].get("cardmarketProductIds")), len(en_printings)
        ),
        "tcgplayerSealed": _pct(
            sum(1 for p in products if p.get("identifiers", {}).get("tcgplayerProductIds")), len(products)
        ),
        "cardmarketSealed": _pct(
            sum(1 for p in products if p.get("identifiers", {}).get("cardmarketProductIds")), len(products)
        ),
        "sealedComplete": _pct(sealed_by_status["complete"], len(products)),
        "translationsKo": _pct(ko_oracles, len(oracles)),
        "translationsZhCn": _pct(zh_oracles, len(oracles)),
    }

    # Per-set breakdown
    by_set: dict[str, dict] = {}
    for s in sets:
        sid = s["id"]
        scards = files.get(sid, {}).get("cards", [])
        sprints = [p for c in scards for p in c["printings"]]
        sen = [p for p in sprints if rbjson.language(p) == "en"]
        ssealed = sealed.get(sid, {}).get("products", [])
        by_set[sid] = {
            "type": s["type"],
            "cardDataStatus": s.get("cardDataStatus", "complete"),
            "cards": len(scards),
            "printings": len(sprints),
            "languages": sorted({rbjson.language(p) for p in sprints} or {r["language"] for r in s["releases"]}),
            "textPct": _pct(sum(1 for c in scards if c.get("text")), len(scards))["pct"],
            "artistEnPct": _pct(sum(1 for p in sen if p.get("artists")), len(sen))["pct"],
            "imagePct": _pct(sum(1 for p in sprints if p.get("image")), len(sprints))["pct"],
            "finishesPct": _pct(sum(1 for p in sprints if p.get("finishes")), len(sprints))["pct"],
            "tcgplayerEnPct": _pct(
                sum(1 for p in sen if p["identifiers"].get("tcgplayerProductIds")), len(sen)
            )["pct"],
            "cardmarketEnPct": _pct(
                sum(1 for p in sen if p["identifiers"].get("cardmarketProductIds")), len(sen)
            )["pct"],
            "sealedTotal": len(ssealed),
            "sealedComplete": sum(1 for p in ssealed if p["contentsStatus"] == "complete"),
        }

    return {
        "totals": {
            "sets": len(sets),
            "setsByType": dict(sorted(collections.Counter(s["type"] for s in sets).items())),
            "oracles": len(oracles),
            "tournamentLegalOracles": tournament_legal_oracles,
            "cards": len(cards),
            "printings": len(printings),
            "printingsByLanguage": dict(sorted(collections.Counter(rbjson.language(p) for p in printings).items())),
            "illustrations": len(ill_clusters),
            "multiEnIllustrations": multi_en_clusters,
            "sealed": len(products),
            "errata": len(errata.get("entries", [])) if errata else 0,
            "rulings": len(rulings.get("rulings", [])) if rulings else 0,
            "rulesKeywords": len(rules.get("keywords", [])) if rules else 0,
        },
        "coverage": coverage,
        "legality": legality_summary,
        "sealed": {
            "byStatus": {k: sealed_by_status.get(k, 0) for k in ("complete", "partial", "unknown")},
            "completePct": coverage["sealedComplete"]["pct"],
            "byCategory": dict(sorted(sealed_by_cat.items())),
            "withCardLists": len(products_with_cards),
            "starterDeckCards": total_decklist_cards,
        },
        "review": _review_counts(),
        "bySet": by_set,
    }


def format_report(report: dict) -> str:
    """Format a compact, readable terminal dashboard."""
    t = report["totals"]
    c = report["coverage"]
    s = report["sealed"]
    lines = [
        "=== rbjson Quality & Coverage Dashboard ===",
        f"Totals: {t['sets']} sets {t['setsByType']} | {t['oracles']} oracles ({t['tournamentLegalOracles']} tournament-legal) "
        f"| {t['cards']} cards | {t['printings']} printings {t['printingsByLanguage']}",
        f"        {t['illustrations']} illustrations ({t['multiEnIllustrations']} multi-EN) | {t['sealed']} sealed "
        f"| {t['errata']} errata | {t['rulings']} rulings | {t['rulesKeywords']} keywords",
        "",
        "Coverage:",
    ]
    rows = [
        ("Card type", c["cardType"]),
        ("Card domains", c["cardDomains"]),
        ("Card rules text", c["cardText"]),
        ("Card layout", c["cardLayout"]),
        ("DFC token faces", c["dfcFaces"]),
        ("Finishes known", c["printingFinishes"]),
        ("Images (any)", c["printingImage"]),
        ("Images (official CDN)", c["printingImageOfficial"]),
        ("Images (TCGplayer scan)", c["printingImageHighresScan"]),
        ("Artists (all)", c["printingArtist"]),
        ("Artists (EN)", c["printingArtistEn"]),
        ("TCGplayer singles (EN)", c["tcgplayerSinglesEn"]),
        ("Cardmarket singles (EN)", c["cardmarketSinglesEn"]),
        ("TCGplayer sealed", c["tcgplayerSealed"]),
        ("Cardmarket sealed", c["cardmarketSealed"]),
        ("Sealed complete", c["sealedComplete"]),
        ("Translations (ko)", c["translationsKo"]),
        ("Translations (zh-cn)", c["translationsZhCn"]),
    ]
    for label, m in rows:
        lines.append(f"  {label:26s} {m['count']:4d} / {m['total']:4d}  ({m['pct']:5.1f}%)")

    lines += [
        "",
        f"Sealed: complete={s['byStatus']['complete']} partial={s['byStatus']['partial']} unknown={s['byStatus']['unknown']} "
        f"({s['completePct']:.1f}% complete; {s['withCardLists']} products with card lists, {s['starterDeckCards']} starter deck cards)",
        "Review queues: " + ", ".join(f"{k}={v}" for k, v in report["review"].items()),
        "",
        "Per-set summary:",
        f"  {'Set':7s} {'Type':8s} {'Cards':>5s} {'Print':>5s} {'Langs':12s} {'Fin%':>6s} {'Img%':>6s} {'TCG%':>6s} {'CM%':>6s} {'Sealed':>8s}",
    ]
    for sid, info in report["bySet"].items():
        langs = ",".join(info["languages"])
        sealed_str = f"{info['sealedComplete']}/{info['sealedTotal']}"
        lines.append(
            f"  {sid:7s} {info['type']:8s} {info['cards']:5d} {info['printings']:5d} {langs:12s} "
            f"{info['finishesPct']:5.1f}% {info['imagePct']:5.1f}% {info['tcgplayerEnPct']:5.1f}% "
            f"{info['cardmarketEnPct']:5.1f}% {sealed_str:>8s}"
        )
    return "\n".join(lines)


def format_markdown(report: dict) -> str:
    """Format a GitHub-flavored markdown summary (ideal for CI step summaries)."""
    t = report["totals"]
    c = report["coverage"]
    lines = [
        "## rbjson Dataset Quality Dashboard",
        "",
        f"- **Inventory:** {t['sets']} sets, {t['oracles']} oracles, {t['cards']} cards, {t['printings']} printings "
        f"(`en`: {t['printingsByLanguage'].get('en', 0)}, `ko`: {t['printingsByLanguage'].get('ko', 0)}, "
        f"`zh-cn`: {t['printingsByLanguage'].get('zh-cn', 0)}), {t['illustrations']} illustrations, {t['sealed']} sealed products",
        f"- **Completeness:** types `{c['cardType']['pct']}%`, domains `{c['cardDomains']['pct']}%`, finishes `{c['printingFinishes']['pct']}%`, "
        f"images `{c['printingImage']['pct']}%`, sealed complete `{c['sealedComplete']['pct']}%` ({c['sealedComplete']['count']}/{c['sealedComplete']['total']})",
        f"- **External IDs (EN):** TCGplayer `{c['tcgplayerSinglesEn']['pct']}%` singles / `{c['tcgplayerSealed']['pct']}%` sealed; "
        f"Cardmarket `{c['cardmarketSinglesEn']['pct']}%` singles / `{c['cardmarketSealed']['pct']}%` sealed",
        "- **Review queues:** " + ", ".join(f"`{k}`: {v}" for k, v in report["review"].items()),
        "",
        "| Set | Type | Cards | Printings | Finishes | Images | TCG (EN) | CM (EN) | Sealed Complete |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for sid, info in report["bySet"].items():
        lines.append(
            f"| `{sid}` | {info['type']} | {info['cards']} | {info['printings']} | "
            f"{info['finishesPct']:.1f}% | {info['imagePct']:.1f}% | {info['tcgplayerEnPct']:.1f}% | "
            f"{info['cardmarketEnPct']:.1f}% | {info['sealedComplete']}/{info['sealedTotal']} |"
        )
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Report rbjson dataset coverage and quality metrics.")
    ap.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    ap.add_argument("--markdown", action="store_true", help="emit GitHub-flavored markdown summary")
    args = ap.parse_args()
    report = collect()
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    elif args.markdown:
        print(format_markdown(report))
    else:
        print(format_report(report))


if __name__ == "__main__":
    main()
