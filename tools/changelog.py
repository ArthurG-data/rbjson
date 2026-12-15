"""Generate machine-readable release diffs (Changes.json) and human-readable release notes (CHANGES.md).

    uv run python tools/changelog.py [--since v0.7.0] [--json dist/Changes.json] [--markdown dist/CHANGES.md]

Compares the current dataset against a baseline git ref (default: the latest v* tag) by loading
sets/sets.json, data/cards/*.json, data/sealed/*.json, legality/events.json, and data/rules/*.json
from git without modifying the working tree.
"""
from __future__ import annotations

import argparse
import collections
import datetime
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import legality
import rbjson

CARD_TRACKED_FIELDS = (
    "name", "subtitle", "type", "superTypes", "domains",
    "energy", "power", "might", "mightBonus",
    "tags", "text", "effect", "keywords", "orientation", "layout", "faces",
)
SET_TRACKED_FIELDS = (
    "type", "collectorNumberMax", "parent", "cardDataStatus",
    "tcgplayerGroupIds", "cardmarketExpansionIds", "releases",
)


def _git(args: list[str], root: Path = rbjson.ROOT) -> str | None:
    res = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    if res.returncode != 0:
        return None
    return res.stdout.strip()


def latest_release_tag(root: Path = rbjson.ROOT, exclude: str | None = None) -> str | None:
    """Most recent v* git tag (sorted by version), skipping ``exclude`` if given."""
    out = _git(["tag", "--list", "v*", "--sort=-v:refname"], root=root)
    if not out:
        return None
    for tag in out.splitlines():
        tag = tag.strip()
        if tag and tag != exclude:
            return tag
    return None


def _git_show_json(ref: str, relpath: str, root: Path = rbjson.ROOT) -> Any | None:
    out = _git(["show", f"{ref}:{relpath}"], root=root)
    if out is None:
        return None
    return json.loads(out)


def _git_list_dir(ref: str, reldir: str, root: Path = rbjson.ROOT) -> list[str]:
    out = _git(["ls-tree", "--name-only", ref, f"{reldir}/"], root=root)
    if not out:
        return []
    return [line.strip() for line in out.splitlines() if line.strip().endswith(".json")]


def load_snapshot_at(ref: str, root: Path = rbjson.ROOT) -> dict[str, Any]:
    """Load dataset snapshot (sets, cards, sealed, legality events, rules) directly from git ``ref``."""
    commit = _git(["rev-parse", f"{ref}^{{commit}}"], root=root)
    if not commit:
        raise ValueError(f"git ref {ref!r} not found")
    sets = _git_show_json(ref, "sets/sets.json", root=root) or []
    files: dict[str, dict[str, Any]] = {}
    for path in _git_list_dir(ref, "data/cards", root=root):
        sid = Path(path).stem
        body = _git_show_json(ref, path, root=root)
        if body is not None:
            files[sid] = body
    sealed: dict[str, dict[str, Any]] = {}
    for path in _git_list_dir(ref, "data/sealed", root=root):
        sid = Path(path).stem
        body = _git_show_json(ref, path, root=root)
        if body is not None:
            sealed[sid] = body
    events_doc = _git_show_json(ref, "legality/events.json", root=root) or {"events": []}
    errata_doc = _git_show_json(ref, "data/rules/errata.json", root=root) or {"entries": []}
    rulings_doc = _git_show_json(ref, "data/rules/rulings.json", root=root) or {"rulings": []}
    return {
        "ref": ref,
        "commit": commit,
        "sets": sets,
        "files": files,
        "sealed": sealed,
        "events": events_doc.get("events", []),
        "errata": errata_doc.get("entries", []),
        "rulings": rulings_doc.get("rulings", []),
    }


def load_current(
    sets: list[dict[str, Any]] | None = None,
    files: dict[str, dict[str, Any]] | None = None,
    sealed: dict[str, dict[str, Any]] | None = None,
    legality_data: tuple[dict[str, Any], dict[str, Any]] | None = None,
    rules: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a snapshot dict from the current working tree (or passed in-memory objects)."""
    sets = rbjson.load_sets() if sets is None else sets
    files = rbjson.load_cards() if files is None else files
    sealed = rbjson.load_sealed() if sealed is None else sealed
    leg_pair = legality.load() if legality_data is None else legality_data
    rules_bundle = rbjson.load_rules() if rules is None else rules
    return {
        "ref": "HEAD",
        "commit": _git(["rev-parse", "HEAD"]),
        "sets": sets,
        "files": files,
        "sealed": sealed,
        "events": (leg_pair[1].get("events", []) if leg_pair is not None else []),
        "errata": ((rules_bundle or {}).get("errata", {}).get("entries", [])),
        "rulings": ((rules_bundle or {}).get("rulings", {}).get("rulings", [])),
    }


def _oracle_key(card: dict[str, Any]) -> str:
    return str(card.get("oracleId") or rbjson.oracle_id(card))


def _index_snapshot(snap: dict[str, Any]) -> dict[str, Any]:
    sets = {s["id"]: s for s in snap["sets"]}
    cards = {c["number"]: c for body in snap["files"].values() for c in body["cards"]}
    printings = {p["id"]: p for c in cards.values() for p in c["printings"]}
    products = {p["id"]: p for body in snap["sealed"].values() for p in body["products"]}
    oracles: dict[str, dict[str, Any]] = {}
    for num in sorted(cards):
        c = cards[num]
        oid = _oracle_key(c)
        if oid not in oracles:
            rec: dict[str, Any] = {"oracleId": oid, "name": c["name"]}
            if c.get("subtitle"):
                rec["subtitle"] = c["subtitle"]
            oracles[oid] = rec
    events = {e["id"]: e for e in snap.get("events", [])}
    return {
        "sets": sets,
        "oracles": oracles,
        "cards": cards,
        "printings": printings,
        "products": products,
        "events": events,
        "errata": snap.get("errata", []),
        "rulings": snap.get("rulings", []),
    }


def _totals(idx: dict[str, Any]) -> dict[str, int]:
    return {
        "sets": len(idx["sets"]),
        "oracles": len(idx["oracles"]),
        "cards": len(idx["cards"]),
        "printings": len(idx["printings"]),
        "products": len(idx["products"]),
        "banEvents": len(idx["events"]),
        "errata": len(idx["errata"]),
        "rulings": len(idx["rulings"]),
    }


def diff_snapshots(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    baseline_ref: str | None = None,
    baseline_commit: str | None = None,
) -> dict[str, Any]:
    """Compute a deterministic structured diff between ``before`` and ``after`` snapshots."""
    b = _index_snapshot(before)
    a = _index_snapshot(after)

    sets_added = sorted(set(a["sets"]) - set(b["sets"]))
    sets_removed = sorted(set(b["sets"]) - set(a["sets"]))
    sets_changed = []
    for sid in sorted(set(a["sets"]) & set(b["sets"])):
        changed_fields = [f for f in SET_TRACKED_FIELDS if a["sets"][sid].get(f) != b["sets"][sid].get(f)]
        if changed_fields:
            sets_changed.append({"id": sid, "fields": changed_fields})

    oracles_added = [a["oracles"][oid] for oid in sorted(set(a["oracles"]) - set(b["oracles"]))]
    oracles_removed = [b["oracles"][oid] for oid in sorted(set(b["oracles"]) - set(a["oracles"]))]

    cards_added = sorted(set(a["cards"]) - set(b["cards"]))
    cards_removed = sorted(set(b["cards"]) - set(a["cards"]))
    cards_changed = []
    for cid in sorted(set(a["cards"]) & set(b["cards"])):
        changed_fields = [f for f in CARD_TRACKED_FIELDS if a["cards"][cid].get(f) != b["cards"][cid].get(f)]
        if changed_fields:
            cards_changed.append({"id": cid, "fields": changed_fields})

    printings_added = sorted(set(a["printings"]) - set(b["printings"]))
    printings_removed = sorted(set(b["printings"]) - set(a["printings"]))
    by_lang_added = dict(sorted(collections.Counter(rbjson.language(a["printings"][pid]) for pid in printings_added).items()))
    by_lang_removed = dict(sorted(collections.Counter(rbjson.language(b["printings"][pid]) for pid in printings_removed).items()))

    products_added = sorted(set(a["products"]) - set(b["products"]))
    products_removed = sorted(set(b["products"]) - set(a["products"]))
    products_status_changed = []
    for pid in sorted(set(a["products"]) & set(b["products"])):
        bs = b["products"][pid].get("contentsStatus")
        as_ = a["products"][pid].get("contentsStatus")
        if bs != as_:
            products_status_changed.append({"id": pid, "before": bs, "after": as_})

    events_added = sorted(set(a["events"]) - set(b["events"]))
    events_removed = sorted(set(b["events"]) - set(a["events"]))

    baseline: dict[str, Any] = {"ref": baseline_ref or before.get("ref") or "unknown"}
    commit = baseline_commit or before.get("commit")
    if commit:
        baseline["commit"] = commit

    return {
        "baseline": baseline,
        "summary": {
            "before": _totals(b),
            "after": _totals(a),
            "setsAdded": len(sets_added),
            "setsRemoved": len(sets_removed),
            "setsChanged": len(sets_changed),
            "oraclesAdded": len(oracles_added),
            "oraclesRemoved": len(oracles_removed),
            "cardsAdded": len(cards_added),
            "cardsRemoved": len(cards_removed),
            "cardsChanged": len(cards_changed),
            "printingsAdded": len(printings_added),
            "printingsRemoved": len(printings_removed),
            "productsAdded": len(products_added),
            "productsRemoved": len(products_removed),
            "productsStatusChanged": len(products_status_changed),
            "banEventsAdded": len(events_added),
            "banEventsRemoved": len(events_removed),
        },
        "sets": {
            "added": sets_added,
            "removed": sets_removed,
            "changed": sets_changed,
        },
        "oracles": {
            "added": oracles_added,
            "removed": oracles_removed,
        },
        "cards": {
            "added": cards_added,
            "removed": cards_removed,
            "changed": cards_changed,
        },
        "printings": {
            "added": printings_added,
            "removed": printings_removed,
            "byLanguageAdded": by_lang_added,
            "byLanguageRemoved": by_lang_removed,
        },
        "products": {
            "added": products_added,
            "removed": products_removed,
            "statusChanged": products_status_changed,
        },
        "banEvents": {
            "added": events_added,
            "removed": events_removed,
        },
    }


def render_markdown(data: dict[str, Any], *, version: str | None = None, date: str | None = None) -> str:
    """Render a concise GitHub-flavored CHANGES.md release summary from diff_snapshots() output."""
    s = data["summary"]
    b, a = s["before"], s["after"]
    base_ref = data["baseline"]["ref"]
    heading = f"# rbjson {version}" if version else "# rbjson Changes"
    sub = f" (dated `{date}`, vs `{base_ref}`)" if date else f" (vs `{base_ref}`)"
    lines = [
        f"{heading}{sub}",
        "",
        "## Dataset Totals",
        "",
        "| Entity | Baseline | Current | Delta |",
        "|---|---:|---:|---:|",
    ]
    for label, key in (
        ("Sets", "sets"),
        ("Oracles", "oracles"),
        ("Cards", "cards"),
        ("Printings", "printings"),
        ("Sealed products", "products"),
        ("Ban events", "banEvents"),
        ("Errata entries", "errata"),
        ("Rulings", "rulings"),
    ):
        delta = a[key] - b[key]
        sign = "+" if delta > 0 else ""
        lines.append(f"| {label} | {b[key]:,} | {a[key]:,} | {sign}{delta:,} |")

    lines.append("")
    lines.append("## Highlights")
    lines.append("")
    if data["sets"]["added"]:
        lines.append(f"- **Sets added ({len(data['sets']['added'])}):** {', '.join(f'`{x}`' for x in data['sets']['added'])}")
    if data["sets"]["removed"]:
        lines.append(f"- **Sets removed ({len(data['sets']['removed'])}):** {', '.join(f'`{x}`' for x in data['sets']['removed'])}")
    lines.append(
        f"- **Cards:** +{s['cardsAdded']:,} added, -{s['cardsRemoved']:,} removed, {s['cardsChanged']:,} updated"
    )
    lang_bits = ", ".join(f"`{k}`: +{v:,}" for k, v in data["printings"]["byLanguageAdded"].items())
    lang_str = f" ({lang_bits})" if lang_bits else ""
    lines.append(
        f"- **Printings:** +{s['printingsAdded']:,} added{lang_str}, -{s['printingsRemoved']:,} removed"
    )
    lines.append(
        f"- **Sealed products:** +{s['productsAdded']:,} added, -{s['productsRemoved']:,} removed, "
        f"{s['productsStatusChanged']:,} `contentsStatus` upgrades"
    )
    if data["banEvents"]["added"]:
        lines.append(
            f"- **Ban events added ({len(data['banEvents']['added'])}):** "
            + ", ".join(f"`{e}`" for e in data["banEvents"]["added"])
        )
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate Changes.json and CHANGES.md against a baseline git ref.")
    ap.add_argument("--since", metavar="REF", help="baseline git ref (default: latest v* tag)")
    ap.add_argument("--version", default="0.0.0-dev")
    ap.add_argument("--date", type=datetime.date.fromisoformat)
    ap.add_argument("--json", type=Path, dest="json_out", help="write Changes.json document to this path")
    ap.add_argument("--markdown", type=Path, dest="md_out", help="write CHANGES.md to this path")
    args = ap.parse_args()

    ref = args.since or latest_release_tag(exclude=f"v{args.version}")
    if not ref:
        sys.exit("changelog.py: no baseline git ref or v* tag found; pass --since REF")
    before = load_snapshot_at(ref)
    after = load_current()
    diff = diff_snapshots(before, after, baseline_ref=ref)
    date_str = args.date.isoformat() if args.date else datetime.datetime.now(datetime.UTC).date().isoformat()
    doc = {"meta": {"version": args.version, "date": date_str}, "data": diff}
    md = render_markdown(diff, version=args.version, date=date_str)

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.md_out:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(md, encoding="utf-8")
    if not args.json_out and not args.md_out:
        print(md)


if __name__ == "__main__":
    main()
