"""Rebuild data/cards/<set>.json from Riot's card gallery.

    uv run python tools/import_gallery.py [--refresh] [--locale ko-kr ...] [--cache .cache]

The gallery is read from .cache/gallery-<locale>.json when it is there; --refresh fetches it from Riot again.

Every gallery entry is one printing. Entries that share a number (OGN-119/298 and OGN-119a/298) are one card
with two printings; the card's facts come from the entry without a suffix when there is one. A variant whose
entry disagrees with the base on a fact (the gallery tags some alternate arts differently) is listed in
review/gallery.json and takes the base's facts. A set the gallery lists that sets/sets.json does not is reported
and skipped, so a new set is added by hand first, with its type.

English is built first. Then each locale in LOCALES is fetched and its entries are matched to the English ones
by gallery id: an entry whose card image differs from the English entry's is a printing in that language
(``OGN-119a~ko``), filed on the same card, and the card gains the entry's name in ``names`` (and its subtitle
in ``subtitles``). An entry whose image equals the English one is a translated page over English cards and adds
nothing. An entry a locale has that English lacks is reported and not written.
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from pathlib import Path

import decisions
import gallery
import keywords
import rbjson

CODE = re.compile(r"^(?P<set>[A-Z]{3})-(?P<core>[A-Z]*[0-9]+)(?P<suffix>[a*]?)(?:/[0-9]+)?$")
SCALARS = ("energy", "power", "might", "mightBonus")
# Locales merged into the English cards. Riot also serves fr-fr, de-de, es-es, it-it and ja-jp, but in each of
# them every card image equals English (measured 2026-12-14), so they hold no localized printings yet. Add a
# locale here when --probe-locales reports non-English card images.
LOCALES = ("ko-kr", "zh-cn")
# Facts the gallery gets wrong, checked by hand against the printed card. Each names what the gallery says and what
# the card prints, so a correction Riot has since made in the gallery is reported and can be removed.
CORRECTIONS = decisions.GALLERY_CORRECTIONS
TAG_REVIEW = rbjson.ROOT / "review" / "gallery-tags.json"


def parse_code(public_code: str) -> tuple[str, str, str]:
    """(set, card number, suffix) of a gallery code: "OGN-119a/298" -> ("OGN", "OGN-119", "a"),
    "RAD-R04a" -> ("RAD", "RAD-R04", "a"), "UNL-T01" -> ("UNL", "UNL-T01", "")."""
    m = CODE.match(public_code)
    if not m:
        raise ValueError(f"unrecognised card code: {public_code}")
    core = m["core"]
    if core.isdigit():
        core = f"{int(core):03d}"
    return m["set"], f"{m['set']}-{core}", m["suffix"]


def _ids(block: dict | None, key: str) -> list[str]:
    return [v["id"] for v in (block or {}).get(key, [])]


def _rich_text(entry: dict, field: str) -> str | None:
    return keywords.clean_text(((entry.get(field) or {}).get("richText") or {}).get("body"))


def card_facts(entry: dict) -> dict:
    """The facts every printing of a card shares, from one gallery entry."""
    facts: dict = {"name": entry["name"]}
    if entry.get("subtitle"):
        facts["subtitle"] = entry["subtitle"]
    types = _ids(entry.get("cardType"), "type")
    if types:
        facts["type"] = types[0]
    supers = _ids(entry.get("cardType"), "superType")
    if supers:
        facts["superTypes"] = supers
    domains = _ids(entry.get("domain"), "values")
    if domains:
        facts["domains"] = domains
    for key in SCALARS:
        value = (entry.get(key) or {}).get("value")
        if value is not None:
            facts[key] = int(value["id"])
    tags = (entry.get("tags") or {}).get("tags")
    if tags:
        facts["tags"] = tags
    text = _rich_text(entry, "text")
    if text:
        facts["text"] = text
    effect = _rich_text(entry, "effect")
    if effect:
        facts["effect"] = effect
    kws = keywords.extract(text, effect)
    if kws:
        facts["keywords"] = kws
    orientation = entry.get("orientation")
    if orientation in ("portrait", "landscape"):
        facts["orientation"] = orientation
    return facts


def printing(entry: dict, printing_id: str, suffix: str, language: str) -> dict:
    p: dict = {"id": printing_id}
    if language != "en":
        p["language"] = language
    p["collectorNumber"] = int(entry["collectorNumber"])
    if suffix:
        p["suffix"] = suffix
    p["rarity"] = entry["rarity"]["value"]["id"]
    url = entry["cardImage"]["url"]
    p["image"] = url
    p["imageStatus"] = "official"
    p["imageUris"] = {"riot": url}
    artists = [v["label"] for v in (entry.get("illustrator") or {}).get("values", [])]
    if artists:
        p["artists"] = artists
    p["source"] = "riot-gallery"
    p["identifiers"] = {"galleryId": entry["id"], "publicCode": entry["publicCode"]}
    return p


def _sort_key(printing_id: str) -> tuple:
    _, number, suffix = rbjson.split_id(printing_id)
    core = number.split("-", 1)[1]
    kind = 0 if core.isdigit() else {"S": 1, "R": 2, "T": 3}[core[0]]
    return kind, int(re.sub(r"[^0-9]", "", core)), suffix


def load_corrections(path: Path = CORRECTIONS) -> dict[str, dict[str, dict]]:
    """{target: {field: correction}} from corrections/gallery.json, where target is printing id when ``printing`` is
    given, else card number."""
    if not path.exists():
        return {}
    out: dict[str, dict[str, dict]] = collections.defaultdict(dict)
    for c in json.loads(path.read_text(encoding="utf-8")):
        target = c.get("printing") or c["card"]
        out[target][c["field"]] = c
    return dict(out)


def _same(field: str, a, b) -> bool:
    """Whether two values of ``field`` say the same: tags are a set, in whatever order a source lists them."""
    if field == "tags" and isinstance(a, list) and isinstance(b, list):
        return sorted(a) == sorted(b)
    return a == b


def _corrected(facts: dict, fixes: dict[str, dict]) -> dict:
    """``facts`` with each field the gallery states as the correction expects replaced by the printed value."""
    out = dict(facts)
    for field, fix in fixes.items():
        if out.get(field) == fix["gallery"]:
            if fix["printed"] is None:
                out.pop(field, None)
            else:
                out[field] = fix["printed"]
    return out


def correction_notes(entries: list[dict], corrections: dict[str, dict[str, dict]]) -> tuple[list[str], list[str]]:
    """(notes, problems) about the corrections themselves: one the gallery now agrees with is a note (remove it), one
    whose card the gallery now states otherwise, or no longer lists, is a problem (look at the card again)."""
    card_facts_by_key: dict[str, dict] = {}
    for entry in entries:
        _, number, suffix = parse_code(entry["publicCode"])
        pid = f"{number}{suffix}"
        if pid in corrections:
            card_facts_by_key[pid] = card_facts(entry)
        if number in corrections and (not suffix or number not in card_facts_by_key):
            card_facts_by_key[number] = card_facts(entry)
    notes, problems = [], []
    for target, fixes in sorted(corrections.items()):
        for field, fix in sorted(fixes.items()):
            if target not in card_facts_by_key:
                problems.append(f"mappings/gallery_corrections.json: the gallery no longer lists {target}")
                continue
            said = card_facts_by_key[target].get(field)
            if _same(field, said, fix["printed"]):
                notes.append(f"mappings/gallery_corrections.json: the gallery now gives {target} its printed {field}; remove the correction")
            elif said != fix["gallery"]:
                problems.append(f"mappings/gallery_corrections.json: the gallery now gives {target} {field} {said!r}, neither "
                                f"{fix['gallery']!r} nor the printed {fix['printed']!r}: check the card again")
    return notes, problems


def _normalize_facts(number: str, facts: dict) -> dict:
    """Ensure untyped gallery marker tokens carry type='token', and every card carries its canonical layout."""
    out = dict(facts)
    if "type" not in out and ("token" in out.get("superTypes", []) or "-T" in number):
        rebuilt: dict = {}
        placed = False
        for k, v in out.items():
            if not placed and k in ("superTypes", "domains", "energy", "power", "might", "mightBonus", "tags", "text", "orientation"):
                rebuilt["type"] = "token"
                placed = True
            rebuilt[k] = v
        if not placed:
            rebuilt["type"] = "token"
        out = rebuilt
    out["layout"] = rbjson.card_layout({"number": number, **out})
    return out


def build_files(entries: list[dict], known_sets: set[str], language: str = "en",
                corrections: dict[str, dict[str, dict]] | None = None) -> tuple[dict[str, dict], list[str], list[dict]]:
    """data/cards file bodies by set, the problems met on the way (unknown sets), and the variants that disagree
    with their base entry on a card fact, one record per differing field. ``corrections`` (load_corrections) fix
    what the gallery states wrongly, on the card or on a specific printing."""
    corrections = corrections or {}
    problems: list[str] = []
    disagreements: list[dict] = []
    by_card: dict[str, list[tuple[str, str, dict]]] = collections.defaultdict(list)
    for entry in entries:
        set_id, number, suffix = parse_code(entry["publicCode"])
        if set_id not in known_sets:
            problems.append(f"{entry['publicCode']}: set {set_id} is not in sets/sets.json")
            continue
        by_card[number].append((f"{number}{suffix}", suffix, entry))

    files: dict[str, dict] = collections.defaultdict(lambda: {"cards": []})
    for number in sorted(by_card, key=_sort_key):
        variants = sorted(by_card[number], key=lambda v: _sort_key(v[0]))
        base_pid, _, base = next(((pid, suffix, e) for pid, suffix, e in variants if not suffix), variants[0])
        card_fixes = corrections.get(number, {})
        base_fixes = {**card_fixes, **corrections.get(base_pid, {})}
        facts = _normalize_facts(number, _corrected(card_facts(base), base_fixes))
        for pid, _, entry in variants:
            if entry is base:
                continue
            var_fixes = {**card_fixes, **corrections.get(pid, {})}
            other = _normalize_facts(number, _corrected(card_facts(entry), var_fixes))
            for field in sorted(set(facts) | set(other)):
                a, b = facts.get(field), other.get(field)
                if field in ("text", "effect"):
                    same = keywords.strip_reminder(a) == keywords.strip_reminder(b)
                else:
                    same = _same(field, a, b)
                if not same:
                    disagreements.append({"printing": pid, "base": base["publicCode"], "field": field,
                                          "printing_value": b, "base_value": a})
        card = {"number": number, **facts,
                "printings": [printing(e, pid, suffix, language) for pid, suffix, e in variants]}
        files[number.split("-", 1)[0]]["cards"].append(card)
    return dict(files), problems, disagreements


def merge_locale(files: dict[str, dict], english: list[dict], entries: list[dict], language: str,
                 releases: dict[str, set[str]] | None = None,
                 set_names: dict[str, str] | None = None) -> tuple[int, list[str]]:
    """Add one locale's printings to the English ``files`` in place: the entries whose image differs from the
    English entry's. Returns the printings added and any problems found (entries English lacks whose image is not
    an English duplicate, or sets with localized printings that lack a release in sets/sets.json)."""
    live = {e["id"]: e["cardImage"]["url"] for e in english}
    en_images = set(live.values())
    twins = {p["identifiers"]["galleryId"]: (card, p) for body in files.values() for card in body["cards"]
             for p in card["printings"] if rbjson.language(p) == "en"}
    problems: list[str] = []
    added: dict[str, list[tuple[dict, dict]]] = collections.defaultdict(list)
    missing_release: collections.Counter[str] = collections.Counter()
    for entry in entries:
        if entry["id"] not in live:
            # Non-English Riot locales occasionally carry stray CMS draft duplicates (e.g. OGN-189/000) whose image
            # is already an English card image; ignore those rather than failing the import.
            if entry["cardImage"]["url"] in en_images:
                continue
            problems.append(f"{entry['publicCode']}: the {language} gallery has entry {entry['id']}, English does not")
            continue
        if entry["id"] not in twins or entry["cardImage"]["url"] == live[entry["id"]]:
            continue
        card, twin = twins[entry["id"]]
        set_id = card["number"].split("-", 1)[0]
        if releases is not None and set_id in releases and language not in releases[set_id]:
            missing_release[set_id] += 1
            continue
        added[card["number"]].append((twin, entry))
    for set_id, count in sorted(missing_release.items()):
        label = f" ({set_names[set_id]})" if set_names and set_id in set_names else ""
        problems.append(f"set {set_id}: the {language} gallery has {count} localized printings{label}; "
                        f"add a {language} release to sets/sets.json")
    n = 0
    for body in files.values():
        for card in body["cards"]:
            found = added.get(card["number"])
            if not found:
                continue
            for twin, entry in found:
                p = printing(entry, twin["id"] + "~" + language, twin.get("suffix", ""), language)
                p["rarity"], p["collectorNumber"] = twin["rarity"], twin["collectorNumber"]
                card["printings"].append(p)
                n += 1
            # the base printing's entry names the card, else the first variant that has a printing
            ordered_entries = [e for t, e in found if not t.get("suffix")] + [e for t, e in found if t.get("suffix")]
            entry = ordered_entries[0]
            loc_subtitle = next((e["subtitle"] for e in ordered_entries if e.get("subtitle")), None)
            loc_text = next((t for e in ordered_entries if (t := _rich_text(e, "text"))), None)
            loc_effect = next((t for e in ordered_entries if (t := _rich_text(e, "effect"))), None)
            rebuilt = {}
            for key, value in card.items():
                if key not in rebuilt:
                    rebuilt[key] = value
                if key == "name":
                    rebuilt["names"] = {**card.get("names", {"en": card["name"]}), language: entry["name"]}
                if key == "subtitle" and loc_subtitle:
                    rebuilt["subtitles"] = {**card.get("subtitles", {"en": card["subtitle"]}), language: loc_subtitle}
                if key == "text" and loc_text:
                    rebuilt["texts"] = {**card.get("texts", {"en": card["text"]}), language: loc_text}
                if key == "effect" and loc_effect:
                    rebuilt["effects"] = {**card.get("effects", {"en": card["effect"]}), language: loc_effect}
            card.clear()
            card.update(rebuilt)
    return n, problems


def probe_unmerged_locales(english: list[dict], cache: Path, refresh: bool = False,
                           locales: tuple[str, ...] = gallery.MONITORED_LOCALES) -> dict[str, int]:
    """Count localized (non-English image) entries in monitored Riot locales that are not yet in LOCALES."""
    live = {e["id"]: e["cardImage"]["url"] for e in english}
    counts: dict[str, int] = {}
    for locale in locales:
        entries = gallery.cards(gallery.fetch(locale, cache, refresh))
        counts[locale] = sum(1 for e in entries if e["id"] in live and e["cardImage"]["url"] != live[e["id"]])
    return counts


def others(on_disk: dict[str, dict], files: dict[str, dict], listed: set[str]) -> dict[str, dict | None]:
    """The card files this run did not rebuild. A set the gallery no longer lists (``listed`` is the gallery's own set
    list) loses its gallery printings, and the printings import_tcgcsv minted stay for it to manage; None for a file
    left with no card. A set the gallery still lists but sent no entry for is kept as it is: that is a short answer
    from the gallery, not a removal."""
    out: dict[str, dict | None] = {}
    for stem, body in on_disk.items():
        if stem in files:
            continue
        if stem in listed:
            out[stem] = body
            print(f"the gallery lists set {stem} but sent no entry for it: cards/{stem}.json is kept as it is",
                  file=sys.stderr)
            continue
        cards = [{**c, "printings": [p for p in c["printings"] if p["source"] != "riot-gallery"]} for c in body["cards"]]
        cards = [c for c in cards if c["printings"]]
        out[stem] = {**body, "cards": cards} if cards else None
    return out


def reprint_tags(files: dict[str, dict]) -> list[dict]:
    """The cards of one name and subtitle (one oracleId) whose tags differ, each with its tags. The gallery often
    tags a showcase reprint without its region, which the printed card has; a tag checked against the card goes in
    corrections/gallery.json."""
    groups: dict[str, list[dict]] = collections.defaultdict(list)
    for body in files.values():
        for card in body["cards"]:
            groups[rbjson.oracle_key(card)].append(card)
    return [{"card": ", ".join(filter(None, (cards[0]["name"], cards[0].get("subtitle")))),
             "tags": {c["number"]: c.get("tags", []) for c in cards}}
            for cards in groups.values() if len({tuple(sorted(c.get("tags", []))) for c in cards}) > 1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--locale", action="append", help="a locale to merge into the English cards (repeatable); default LOCALES")
    ap.add_argument("--cache", type=Path, default=rbjson.ROOT / ".cache")
    ap.add_argument("--refresh", action="store_true", help="fetch the gallery again instead of reading the cache")
    ap.add_argument("--probe-locales", action="store_true",
                    help="also check monitored locales (fr-fr, de-de, es-es, it-it, ja-jp) for newly localized card images")
    args = ap.parse_args()
    sets_list = rbjson.load_sets()
    known = {s["id"] for s in sets_list}
    releases = {s["id"]: {r["language"] for r in s["releases"]} for s in sets_list}
    existing_cards = rbjson.load_cards()
    expected_en = {
        p["identifiers"]["galleryId"]
        for body in existing_cards.values()
        for c in body["cards"]
        for p in c["printings"]
        if p.get("source") == "riot-gallery" and rbjson.language(p) == "en"
    }
    retries = 3 if args.refresh else 0
    g = gallery.fetch("en-us", args.cache, args.refresh, expect_ids=expected_en, retries=retries)
    for s in gallery.sets(g):
        if s["id"] not in known:
            print(f"new set {s['id']} ({s['name']}, {s['collectorNumberMax']} cards): add it to sets/sets.json")
    english = gallery.cards(g)
    expected_loc = {e["id"] for e in english}
    corrections = load_corrections()
    notes, problems = correction_notes(english, corrections)
    files, unknown, disagreements = build_files(english, known, corrections=corrections)
    problems += unknown
    for locale in args.locale or LOCALES:
        language = gallery.language(locale)
        loc_gallery = gallery.fetch(locale, args.cache, args.refresh, expect_ids=expected_loc, retries=retries)
        loc_set_names = {s["id"]: s["name"] for s in gallery.sets(loc_gallery)}
        added, found = merge_locale(files, english, gallery.cards(loc_gallery), language,
                                    releases=releases, set_names=loc_set_names)
        print(f"{locale}: {added} {language} printings")
        problems += found
    if args.probe_locales:
        for locale, count in probe_unmerged_locales(english, args.cache, args.refresh).items():
            if count:
                notes.append(f"monitored locale {locale} now serves {count} non-English card images: add it to LOCALES")
    rest = others(existing_cards, files, {s["id"] for s in gallery.sets(g)})
    kept = {stem: body for stem, body in rest.items() if body is not None}
    for stem, body in {**kept, **files}.items():
        rbjson.dump(rbjson.CARDS / f"{stem}.json", body)
    for stem in sorted(set(rest) - set(kept)):
        (rbjson.CARDS / f"{stem}.json").unlink()
        print(f"removed cards/{stem}.json: the gallery no longer lists set {stem}")
    rbjson.dump(rbjson.ROOT / "review" / "gallery.json", disagreements)
    rbjson.dump(TAG_REVIEW, reprint_tags(files))
    n = sum(len(b["cards"]) for b in files.values())
    m = sum(len(c["printings"]) for b in files.values() for c in b["cards"])
    print(f"wrote {len(files)} files: {n} cards, {m} printings; {len(disagreements)} disagreements in review/gallery.json")
    if notes:
        print("\n".join(notes))
    if problems:
        print("\n".join(problems), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
