"""Format legality, banlist history replay, AllOracles builder, and live Rules Hub drift check.

    uv run python tools/legality.py [--as-of YYYY-MM-DD] [--online]

Source files live in legality/:
  - legality/formats.json : the five official Riftbound formats, deck rules, and 2028 rotation schedule
  - legality/events.json  : append-only chronological ban/unban event ledger keyed by oracleId

From those files and sets/sets.json + data/cards/*.json, this module computes:
  - Legality.json data (active ban lists, legal set pools, rotation schedule, and full history as of a date)
  - isTournamentLegal and Scryfall-style legalities ({standard, two_v_two, korea_standard, limited, ffa})
    for every oracle, card, and printing
  - AllOracles.json data (one canonical gameplay record per oracleId, Scryfall oracle_cards equivalent)

--online fetches Riot's English and Korean Rules Hub pages and verifies that our replayed active ban lists
for standard, two_v_two, and korea_standard match Riot's live ban list tables with zero drift.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import html
import json
import re
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

import net
import rbjson

LEGALITY_DIR = rbjson.ROOT / "legality"
FORMATS_FILE = LEGALITY_DIR / "formats.json"
EVENTS_FILE = LEGALITY_DIR / "events.json"

RULES_HUB_EN = "https://playriftbound.com/en-us/rules-hub/"
RULES_HUB_KO = "https://playriftbound.com/ko-kr/rules-hub/"

FORMAT_IDS = ("standard", "two_v_two", "korea_standard", "limited", "ffa")
STATUSES = ("legal", "banned", "not_legal")

_TOKEN_NUMBER = re.compile(r"-T\d+")
_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
_TAG_RE = re.compile(r"<[^>]+>")

# Canonical gameplay fields copied onto each AllOracles.json record (in stable order).
ORACLE_GAMEPLAY_FIELDS = (
    "name",
    "subtitle",
    "type",
    "superTypes",
    "domains",
    "energy",
    "power",
    "might",
    "mightBonus",
    "tags",
    "text",
    "effect",
    "keywords",
    "orientation",
    "layout",
    "faces",
)

# Official Riot Rules Hub naming variants mapped to canonical folded oracle names.
EN_NAME_ALIASES = {
    "dreaming tree": "the dreaming tree",
    "draven vanquisher": "draven, vanquisher",
    "master yi, wuju bladesman": "wuju bladesman, starter",
}

_PROMO_LIKE_TYPES = frozenset({"promo", "box"})


def load(legality_dir: Path = LEGALITY_DIR) -> tuple[dict, dict] | None:
    """Return (formats_doc, events_doc) from legality/, or None when absent."""
    fp, ep = legality_dir / "formats.json", legality_dir / "events.json"
    if not (fp.exists() and ep.exists()):
        return None
    return (
        json.loads(fp.read_text(encoding="utf-8")),
        json.loads(ep.read_text(encoding="utf-8")),
    )


def default_as_of(events_doc: dict | None = None) -> str:
    """Deterministic fallback date when no explicit meta.date is given: the latest ban event effectiveDate."""
    if events_doc and events_doc.get("events"):
        return max(e["effectiveDate"] for e in events_doc["events"])
    return "2026-12-11"


def is_token_card(card: dict) -> bool:
    """True when a card is a token (token type/superType or -Txx token collector number)."""
    return (
        card.get("type") == "token"
        or "token" in card.get("superTypes", [])
        or bool(_TOKEN_NUMBER.search(card["number"]))
    )


def is_oversized_printing(printing: dict) -> bool:
    """True when a printing is an oversized non-tournament-legal promotional card."""
    return bool(printing.get("isOversized")) or "oversized" in (printing.get("variant") or "").casefold()


def set_release_date(set_entry: dict, release_language: str = "any") -> str | None:
    """Release date for a set in `release_language` ('any' returns the earliest known releaseDate)."""
    releases = set_entry.get("releases", [])
    if release_language == "any":
        dates = [r["releaseDate"] for r in releases if r.get("releaseDate")]
        return min(dates) if dates else None
    for r in releases:
        if r.get("language") == release_language:
            return r.get("releaseDate")
    return None


def set_released_as_of(set_entry: dict, as_of: str, release_language: str = "any") -> bool:
    """Whether `set_entry` is released on or before `as_of` for `release_language`."""
    date = set_release_date(set_entry, release_language)
    if release_language != "any":
        return date is not None and date <= as_of
    if date is not None:
        return date <= as_of
    # Promo sets without a street date are treated as available once the game has launched.
    return set_entry.get("type") in _PROMO_LIKE_TYPES


def legal_set_ids(sets: list[dict], fmt: dict, as_of: str) -> list[str]:
    """Sorted set codes released on or before `as_of` for format `fmt`."""
    rel_lang = fmt.get("releaseLanguage", "any")
    non_promo = [s["id"] for s in sets if s.get("type") not in _PROMO_LIKE_TYPES and set_released_as_of(s, as_of, rel_lang)]
    if rel_lang != "any":
        return sorted(non_promo)
    if not non_promo:
        return []
    promos = [s["id"] for s in sets if s.get("type") in _PROMO_LIKE_TYPES and set_released_as_of(s, as_of, "any")]
    return sorted(set(non_promo) | set(promos))


def ban_state(events_doc: dict, fmt: dict, as_of: str) -> set[str]:
    """Set of oracleIds currently banned in `fmt` as of `as_of` (before filtering to the format's card pool)."""
    if not fmt.get("deckRules", {}).get("usesBanList", True):
        return set()
    fid = fmt["id"]
    banned: set[str] = set()
    ordered = sorted(enumerate(events_doc["events"]), key=lambda item: (item[1]["effectiveDate"], item[0]))
    for _, event in ordered:
        if event["effectiveDate"] > as_of:
            break
        if fid not in event["formats"]:
            continue
        action = event["action"]
        for entry in event["entries"]:
            oid = entry["oracleId"]
            if action == "banned":
                banned.add(oid)
            elif action == "unbanned":
                banned.discard(oid)
    return banned


def _oracle_pool_sets(oracle_cards: list[tuple[str, dict]], sets_by_id: dict[str, dict]) -> set[str]:
    """Sets that determine an oracle's release legality: its main sets, or promo/box sets if promo/box-only."""
    non_promo = {stem for stem, _ in oracle_cards if sets_by_id[stem].get("type") not in _PROMO_LIKE_TYPES}
    if non_promo:
        return non_promo
    return {stem for stem, _ in oracle_cards}


def compute_legalities(
    sets: list[dict],
    files: dict[str, dict],
    formats_doc: dict,
    events_doc: dict,
    as_of: str,
) -> tuple[
    dict[str, tuple[bool, dict[str, str]]],
    dict[str, tuple[bool, dict[str, str]]],
    dict[str, tuple[bool, dict[str, str]]],
]:
    """Compute (oracle_legalities, card_legalities, printing_legalities) as of `as_of`.

    Each map holds {id: (isTournamentLegal, {format_id: "legal" | "banned" | "not_legal"})}.
    """
    sets_by_id = {s["id"]: s for s in sets}
    formats = formats_doc["formats"]
    legal_sets_by_fmt = {f["id"]: set(legal_set_ids(sets, f, as_of)) for f in formats}
    bans_by_fmt = {f["id"]: ban_state(events_doc, f, as_of) for f in formats}
    all_not_legal = {f["id"]: "not_legal" for f in formats}

    by_oracle: dict[str, list[tuple[str, dict]]] = collections.defaultdict(list)
    for stem, body in files.items():
        for card in body["cards"]:
            oid = card.get("oracleId") or rbjson.oracle_id(card)
            by_oracle[oid].append((stem, card))

    oracle_out: dict[str, tuple[bool, dict[str, str]]] = {}
    card_out: dict[str, tuple[bool, dict[str, str]]] = {}
    printing_out: dict[str, tuple[bool, dict[str, str]]] = {}

    for oid, entries in by_oracle.items():
        token = any(is_token_card(c) for _, c in entries)
        pool_sets = _oracle_pool_sets(entries, sets_by_id)
        if token:
            o_tl = False
            o_leg = dict(all_not_legal)
        else:
            o_leg = {}
            for fmt in formats:
                fid = fmt["id"]
                in_pool = bool(pool_sets & legal_sets_by_fmt[fid])
                if not in_pool:
                    o_leg[fid] = "not_legal"
                elif oid in bans_by_fmt[fid]:
                    o_leg[fid] = "banned"
                else:
                    o_leg[fid] = "legal"
            o_tl = any(status != "not_legal" for status in o_leg.values())
        oracle_out[oid] = (o_tl, o_leg)

        for stem, card in entries:
            set_entry = sets_by_id[stem]
            card_set_released = (
                (stem in legal_sets_by_fmt["standard"])
                if set_entry.get("type") not in _PROMO_LIKE_TYPES
                else o_tl
            )
            c_tl = (not token) and o_tl and card_set_released
            c_leg = dict(o_leg) if c_tl else dict(all_not_legal)
            card_out[card["number"]] = (c_tl, c_leg)

            for p in card["printings"]:
                lang = rbjson.language(p)
                lang_release = set_release_date(set_entry, lang) if lang != "en" else None
                lang_released = lang_release is None or lang_release <= as_of
                p_tl = c_tl and (not is_oversized_printing(p)) and lang_released
                p_leg = dict(c_leg) if p_tl else dict(all_not_legal)
                printing_out[p["id"]] = (p_tl, p_leg)

    return oracle_out, card_out, printing_out


def build_oracles(
    sets: list[dict],
    files: dict[str, dict],
    oracle_legalities: dict[str, tuple[bool, dict[str, str]]],
) -> dict[str, dict]:
    """Build AllOracles.json data keyed by oracleId (Scryfall oracle_cards equivalent)."""
    sets_by_id = {s["id"]: s for s in sets}
    grouped: dict[str, list[tuple[str, dict]]] = collections.defaultdict(list)
    for stem, body in files.items():
        for card in body["cards"]:
            oid = card.get("oracleId") or rbjson.oracle_id(card)
            grouped[oid].append((stem, card))

    out: dict[str, dict] = {}
    for oid in sorted(grouped):
        entries = grouped[oid]
        # Canonical card preference: main set first, earliest release date, most complete facts, card number.
        ordered = sorted(
            entries,
            key=lambda item: (
                sets_by_id[item[0]].get("type") in _PROMO_LIKE_TYPES,
                set_release_date(sets_by_id[item[0]], "any") or "9999-12-31",
                "type" not in item[1],
                "text" not in item[1],
                item[1]["number"],
            ),
        )
        canonical = ordered[0][1]
        record: dict = {"oracleId": oid}
        for field in ORACLE_GAMEPLAY_FIELDS:
            if field in canonical:
                record[field] = canonical[field]
            else:
                fallback = next((c[field] for _, c in ordered[1:] if field in c), None)
                if fallback is not None:
                    record[field] = fallback

        is_tl, legalities = oracle_legalities[oid]
        record["isTournamentLegal"] = is_tl
        record["legalities"] = dict(legalities)

        release_dates = [
            d for stem, _ in entries
            if (d := set_release_date(sets_by_id[stem], "any")) is not None
        ]
        if release_dates:
            record["firstReleasedAt"] = min(release_dates)

        record["cardIds"] = sorted(c["number"] for _, c in entries)
        record["printingIds"] = sorted(p["id"] for _, c in entries for p in c["printings"])
        out[oid] = record
    return out


def document(
    sets: list[dict],
    files: dict[str, dict],
    formats_doc: dict,
    events_doc: dict,
    as_of: str,
) -> dict:
    """Build the `data` payload of Legality.json as of `as_of`."""
    oracle_leg, _, _ = compute_legalities(sets, files, formats_doc, events_doc, as_of)
    formats_out: dict[str, dict] = {}
    for fmt in formats_doc["formats"]:
        fid = fmt["id"]
        banned_ids = sorted(oid for oid, (_, leg) in oracle_leg.items() if leg[fid] == "banned")
        formats_out[fid] = {
            **fmt,
            "legalSetIds": legal_set_ids(sets, fmt, as_of),
            "bannedOracleIds": banned_ids,
        }
    return {
        "asOf": as_of,
        "formats": formats_out,
        "rotationSchedule": formats_doc["rotationSchedule"],
        "events": events_doc["events"],
    }


def _validator(def_name: str) -> Draft202012Validator:
    schema = json.loads((rbjson.SCHEMAS / "legality.schema.json").read_text(encoding="utf-8"))
    target = {"$ref": f"#/$defs/{def_name}", "$defs": schema["$defs"]}
    return Draft202012Validator(target, format_checker=FormatChecker())


def _canonical_display_name(card: dict) -> str:
    return f"{card['name']}, {card['subtitle']}" if card.get("subtitle") else card["name"]


def validate(
    sets: list[dict],
    files: dict[str, dict],
    formats_doc: dict,
    events_doc: dict,
    as_of: str | None = None,
) -> list[str]:
    """Validate legality/formats.json, legality/events.json, cross-references, and compiled Legality.json."""
    errors: list[str] = []
    errors += [
        f"legality/formats.json: {e.json_path}: {e.message}"
        for e in _validator("formatsFile").iter_errors(formats_doc)
    ]
    errors += [
        f"legality/events.json: {e.json_path}: {e.message}"
        for e in _validator("eventsFile").iter_errors(events_doc)
    ]
    if errors:
        return errors

    fmt_counts = collections.Counter(f["id"] for f in formats_doc["formats"])
    errors += [f"legality/formats.json: format {fid} is listed {n} times" for fid, n in fmt_counts.items() if n > 1]
    missing_fmts = [fid for fid in FORMAT_IDS if fid not in fmt_counts]
    if missing_fmts:
        errors.append(f"legality/formats.json: missing required formats {missing_fmts}")

    set_ids = {s["id"] for s in sets}
    block_of_set: dict[str, str] = {}
    for block in formats_doc["rotationSchedule"]["blocks"]:
        if block["status"] == "active":
            for sid in block["sets"]:
                if sid not in set_ids:
                    errors.append(f"legality/formats.json: active rotation block {block['id']} references unknown set {sid}")
        for sid in block["sets"]:
            block_of_set[sid] = block["id"]
    for s in sets:
        if "rotationBlock" in s and s["id"] in block_of_set and s["rotationBlock"] != block_of_set[s["id"]]:
            errors.append(
                f"sets.json: set {s['id']} has rotationBlock {s['rotationBlock']!r}, "
                f"but legality/formats.json places it in {block_of_set[s['id']]!r}"
            )

    formats_by_id = {f["id"]: f for f in formats_doc["formats"]}
    oracle_names: dict[str, set[str]] = collections.defaultdict(set)
    for body in files.values():
        for card in body["cards"]:
            oid = card.get("oracleId") or rbjson.oracle_id(card)
            oracle_names[oid].add(_canonical_display_name(card))

    event_ids: collections.Counter[str] = collections.Counter()
    prev_date = ""
    for event in events_doc["events"]:
        eid = event["id"]
        event_ids[eid] += 1
        if event["effectiveDate"] < prev_date:
            errors.append(f"legality/events.json: event {eid} ({event['effectiveDate']}) is out of chronological order after {prev_date}")
        prev_date = event["effectiveDate"]
        if event["announcedDate"] > event["effectiveDate"]:
            errors.append(f"legality/events.json: event {eid} announcedDate {event['announcedDate']} is after effectiveDate {event['effectiveDate']}")
        for fid in event["formats"]:
            if fid not in formats_by_id:
                errors.append(f"legality/events.json: event {eid} references unknown format {fid}")
            elif not formats_by_id[fid]["deckRules"]["usesBanList"]:
                errors.append(f"legality/events.json: event {eid} targets format {fid} which has usesBanList=false")
        seen_oids: set[str] = set()
        for entry in event["entries"]:
            oid = entry["oracleId"]
            if oid in seen_oids:
                errors.append(f"legality/events.json: event {eid} lists oracleId {oid} more than once")
            seen_oids.add(oid)
            if oid not in oracle_names:
                errors.append(f"legality/events.json: event {eid} references unknown oracleId {oid} ({entry['name']})")
            elif entry["name"] not in oracle_names[oid]:
                errors.append(f"legality/events.json: event {eid} entry {oid} name {entry['name']!r} does not match {sorted(oracle_names[oid])}")
    errors += [f"legality/events.json: event id {eid} is listed {n} times" for eid, n in event_ids.items() if n > 1]

    if not errors:
        compiled = document(sets, files, formats_doc, events_doc, as_of or default_as_of(events_doc))
        errors += [
            f"Legality.json: {e.json_path}: {e.message}"
            for e in _validator("legalityData").iter_errors(compiled)
        ]
    return errors


# ---------------------------------------------------------------------------
# Live Riot Rules Hub drift verification (--online)
# ---------------------------------------------------------------------------

def _clean_html_text(raw: str) -> str:
    text = _TAG_RE.sub("", raw)
    text = html.unescape(text).replace("\xa0", " ").replace("’", "'")
    return " ".join(text.split()).strip()


def _extract_next_data(page_html: str | bytes) -> dict:
    if isinstance(page_html, bytes):
        page_html = page_html.decode("utf-8")
    m = _NEXT_DATA.search(page_html)
    if not m:
        raise ValueError("Rules Hub page contains no __NEXT_DATA__ script")
    return json.loads(m.group(1))


def _rules_hub_rich_text(next_data: dict) -> str:
    blades = next_data.get("props", {}).get("pageProps", {}).get("page", {}).get("blades", [])
    chunks = [b.get("richText", {}).get("body", "") for b in blades if b.get("type") == "articleRichText"]
    return "\n".join(chunks)


def parse_en_rules_hub(next_data: dict) -> dict[str, list[str]]:
    """Extract raw banned card names for 'standard' and 'two_v_two' from EN Rules Hub __NEXT_DATA__."""
    body = _rules_hub_rich_text(next_data)
    out: dict[str, list[str]] = {}
    sections = (
        ("standard", r"<h3>\s*Constructed Format Legality\s*</h3>(.*?)(?=<h3>\s*2v2 Constructed Legality\s*</h3>|$)"),
        ("two_v_two", r"<h3>\s*2v2 Constructed Legality\s*</h3>(.*?)(?=<h3>\s*Core Rules\s*</h3>|$)"),
    )
    for fid, pattern in sections:
        m = re.search(pattern, body, re.S | re.I)
        if not m:
            raise ValueError(f"EN Rules Hub missing section for {fid}")
        fig = re.search(r"<figure[^>]*class=\"table\"[^>]*>(.*?)</figure>", m.group(1), re.S | re.I)
        if not fig:
            raise ValueError(f"EN Rules Hub section {fid} missing ban table")
        items = [_clean_html_text(li) for li in re.findall(r"<li[^>]*>(.*?)</li>", fig.group(1), re.S | re.I)]
        out[fid] = [name for name in items if name]
    return out


def parse_ko_rules_hub(next_data: dict) -> list[str]:
    """Extract raw Korean banned card names for 'korea_standard' from KO Rules Hub __NEXT_DATA__."""
    body = _rules_hub_rich_text(next_data)
    m = re.search(r"<h3>\s*사전 구성 형식 이용 가능 여부\s*</h3>(.*?)(?=<h3>|$)", body, re.S)
    if not m:
        raise ValueError("KO Rules Hub missing Constructed legality section")
    fig = re.search(r"<figure[^>]*class=\"table\"[^>]*>(.*?)</figure>", m.group(1), re.S | re.I)
    if not fig:
        raise ValueError("KO Rules Hub missing ban table")
    cells = [_clean_html_text(td) for td in re.findall(r"<td[^>]*>(.*?)</td>", fig.group(1), re.S | re.I)]
    return [c for c in cells if c]


def _oracle_lookup_tables(files: dict[str, dict]) -> tuple[dict[str, str], dict[str, str]]:
    """Return (folded_en_name -> oracleId, normalized_ko_name -> oracleId) lookup maps."""
    en_map: dict[str, str] = {}
    ko_map: dict[str, str] = {}
    for body in files.values():
        for card in body["cards"]:
            oid = card.get("oracleId") or rbjson.oracle_id(card)
            en_full = _canonical_display_name(card)
            en_map[rbjson.fold(en_full)] = oid
            ko_name = card.get("names", {}).get("ko")
            ko_sub = card.get("subtitles", {}).get("ko")
            if ko_name:
                ko_full = f"{ko_name}, {ko_sub}" if ko_sub else ko_name
                ko_map[" ".join(ko_full.split())] = oid
                if not ko_sub:
                    ko_map[" ".join(ko_name.split())] = oid
    return en_map, ko_map


def resolve_en_name(raw_name: str, en_map: dict[str, str]) -> str | None:
    folded = rbjson.fold(raw_name)
    folded = EN_NAME_ALIASES.get(folded, folded)
    return en_map.get(folded)


def resolve_ko_name(raw_name: str, ko_map: dict[str, str]) -> str | None:
    cleaned = " ".join(raw_name.split())
    return ko_map.get(cleaned)


def diff_against_rules_hub(
    sets: list[dict],
    files: dict[str, dict],
    formats_doc: dict,
    events_doc: dict,
    en_next_data: dict,
    ko_next_data: dict,
    as_of: str,
) -> list[str]:
    """Compare replayed active ban lists against parsed EN and KO Rules Hub __NEXT_DATA__ payloads."""
    errors: list[str] = []
    en_map, ko_map = _oracle_lookup_tables(files)
    oracle_names = {
        (c.get("oracleId") or rbjson.oracle_id(c)): _canonical_display_name(c)
        for b in files.values() for c in b["cards"]
    }
    compiled = document(sets, files, formats_doc, events_doc, as_of)

    en_parsed = parse_en_rules_hub(en_next_data)
    for fid in ("standard", "two_v_two"):
        live_oids: set[str] = set()
        for raw in en_parsed[fid]:
            oid = resolve_en_name(raw, en_map)
            if oid is None:
                errors.append(f"online {fid}: unresolved Rules Hub card name {raw!r}")
            else:
                live_oids.add(oid)
        local_oids = set(compiled["formats"][fid]["bannedOracleIds"])
        for oid in sorted(live_oids - local_oids):
            errors.append(f"online {fid}: live Rules Hub bans {oracle_names.get(oid, oid)} ({oid}) missing from legality/events.json")
        for oid in sorted(local_oids - live_oids):
            errors.append(f"online {fid}: legality/events.json bans {oracle_names.get(oid, oid)} ({oid}) not on live Rules Hub")

    ko_parsed = parse_ko_rules_hub(ko_next_data)
    ko_live_oids: set[str] = set()
    for raw in ko_parsed:
        oid = resolve_ko_name(raw, ko_map)
        if oid is None:
            errors.append(f"online korea_standard: unresolved KO Rules Hub card name {raw!r}")
        else:
            ko_live_oids.add(oid)
    ko_local_oids = set(compiled["formats"]["korea_standard"]["bannedOracleIds"])
    for oid in sorted(ko_live_oids - ko_local_oids):
        errors.append(f"online korea_standard: live KO Rules Hub bans {oracle_names.get(oid, oid)} ({oid}) missing from legality/events.json")
    for oid in sorted(ko_local_oids - ko_live_oids):
        errors.append(f"online korea_standard: legality/events.json bans {oracle_names.get(oid, oid)} ({oid}) not on live KO Rules Hub")
    return errors


def online_errors(
    sets: list[dict],
    files: dict[str, dict],
    formats_doc: dict,
    events_doc: dict,
    as_of: str | None = None,
) -> list[str]:
    """Fetch live EN & KO Rules Hub pages and return any banlist drift errors."""
    en_data = _extract_next_data(net.get(RULES_HUB_EN))
    ko_data = _extract_next_data(net.get(RULES_HUB_KO))
    target_date = as_of or dt.datetime.now(dt.UTC).date().isoformat()
    return diff_against_rules_hub(sets, files, formats_doc, events_doc, en_data, ko_data, target_date)


def main() -> None:
    ap = argparse.ArgumentParser(description="Validate Riftbound format legality and optionally check live Rules Hub drift.")
    ap.add_argument("--as-of", type=dt.date.fromisoformat, help="ISO date to evaluate legality as of (default: today for --online, else latest event date)")
    ap.add_argument("--online", action="store_true", help="verify active ban lists against live playriftbound.com EN/KO Rules Hub")
    args = ap.parse_args()

    loaded = load()
    if loaded is None:
        sys.exit("legality/formats.json or legality/events.json missing")
    formats_doc, events_doc = loaded
    sets, files = rbjson.load_sets(), rbjson.load_cards()
    as_of = args.as_of.isoformat() if args.as_of else (
        dt.datetime.now(dt.UTC).date().isoformat() if args.online else default_as_of(events_doc)
    )
    errors = validate(sets, files, formats_doc, events_doc, as_of=as_of)
    if not errors and args.online:
        errors = online_errors(sets, files, formats_doc, events_doc, as_of=as_of)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        sys.exit(1)
    compiled = document(sets, files, formats_doc, events_doc, as_of)
    summary = ", ".join(
        f"{fid}={len(f['bannedOracleIds'])} banned ({len(f['legalSetIds'])} sets)"
        for fid, f in compiled["formats"].items()
    )
    print(f"ok ({as_of}): {summary}")


if __name__ == "__main__":
    main()
