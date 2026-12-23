"""Check sets/sets.json and data/cards against the schemas and each other. Exits 1 on any problem.

    uv run python tools/validate.py [--since REF] [--online [--images]]

Every set, card, printing and sealed product must carry the UUID data/uuids.json gives it (run tools/uuids.py after the
importers), and the files a build would write must pass what build.py checks: every record's id is its key, each
record file matches its release schema (tools/release_schema.py), and Uuids.json describes the records
(tools/uuids_file.py). --since also checks that no UUID data/uuids.json gave at git REF was dropped or changed.

--online fetches the gallery again (English, and each other language the data has printings in) and reports any
printing whose gallery entry is gone, and any gallery entry the data lacks (in another language, one whose image
differs from English), and asks TCGCSV whether every TCGplayer product id, on a printing or a sealed product, still exists in category 89, and Cardmarket whether every Cardmarket product id is still in its singles list. It also asks whether each
set's key art and logo are still served. --images also
asks Riot whether every card image is still served: about 2,000 requests, so CI runs it only for a release tag. They go
IMAGE_WORKERS at a time, and a 5xx or a dropped connection is retried before it counts (net.head_status).
"""
from __future__ import annotations

import argparse
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cardmarket
import decisions
import gallery
import legality
import net
import rbjson
import release_schema
import sources
import tcgcsv
import uuids
import uuids_file

# The meta of the files checked here. build.py stamps the real version and date.
CHECK_META = {"version": "0.0.0-dev", "date": "2000-01-01"}
IMAGE_WORKERS = 6


def online_errors(sets: list[dict], files: dict[str, dict], images: bool = False,
                  sealed: dict[str, dict] | None = None,
                  legality_data: tuple[dict, dict] | None = None,
                  *, retries: int = 0, retry_delay: float = 20.0, sleep=time.sleep) -> list[str]:
    printings = rbjson.flatten(sets, files)["printings"]
    errors: list[str] = []
    english = {e["id"]: e for e in gallery.cards(gallery.fetch("en-us"))}
    for lang in sorted({p["language"] for p in printings.values()}):
        tag = "" if lang == "en" else f"{lang} "
        locale = "en-us" if lang == "en" else gallery.LOCALE[lang]
        by_gallery = {p["identifiers"]["galleryId"]: pid for pid, p in printings.items()
                      if p["language"] == lang and p["source"] == "riot-gallery"}
        entries = english if lang == "en" else {e["id"]: e for e in gallery.cards(gallery.fetch(locale))}
        # Riot's Next.js ISR / Netlify Durable Cache occasionally omits 1-2 random cards for one TTL window (~15-60s).
        # Retry only when expected entries appear gone, unioning across fresh renders before failing.
        for _ in range(retries):
            if all(gid in entries for gid in by_gallery):
                break
            if retry_delay > 0:
                sleep(retry_delay)
            for e in gallery.cards(gallery.fetch(locale)):
                entries.setdefault(e["id"], e)
        errors += [f"printing {pid}: {tag}gallery entry {gid} is gone" for gid, pid in by_gallery.items() if gid not in entries]
        # English lists every entry as a printing; another language only the entries whose image differs
        wanted = {gid for gid, e in entries.items()
                  if lang == "en" or (gid in english and e["cardImage"]["url"] != english[gid]["cardImage"]["url"])}
        errors += [f"{tag}gallery entry {gid} is not in the data: run tools/import_gallery.py" for gid in sorted(wanted - by_gallery.keys())]
    products = rbjson.flatten(sets, files, sealed)["products"]
    errors += product_errors(printings, products)
    errors += cardmarket_errors(printings, products)
    errors += set_art_errors(sets)
    if legality_data is not None:
        errors += legality.online_errors(sets, files, *legality_data)
    if images:
        errors += image_errors(printings)
    return errors


def product_errors(printings: dict[str, dict], products: dict[str, dict] | None = None) -> list[str]:
    """Each TCGplayer product id the data names, on a printing or a sealed product, that category 89 no longer sells."""
    with tempfile.TemporaryDirectory(prefix="rbjson-online-") as tmp:
        cache = Path(tmp)
        sold = {p.product_id for g in tcgcsv.groups(cache) for p in tcgcsv.products(g["groupId"], cache)}
    return [f"{kind} {key}: TCGplayer product {product_id} is gone from category 89"
            for kind, items in (("printing", printings), ("sealed product", products or {}))
            for key, p in sorted(items.items())
            for product_id in p.get("identifiers", {}).get("tcgplayerProductIds", []) if product_id not in sold]


def cardmarket_errors(printings: dict[str, dict], products: dict[str, dict] | None = None) -> list[str]:
    """Each Cardmarket product id the data names, on a printing or a sealed product, that Cardmarket's singles or
    non-singles list no longer holds."""
    has_singles = any(p.get("identifiers", {}).get("cardmarketProductIds") for p in printings.values())
    has_sealed = any(p.get("identifiers", {}).get("cardmarketProductIds") for p in (products or {}).values())
    if not has_singles and not has_sealed:
        return []
    errors: list[str] = []
    with tempfile.TemporaryDirectory(prefix="rbjson-online-") as tmp:
        cache = Path(tmp)
        if has_singles:
            sold_singles = {p.product_id for p in cardmarket.singles(cache)}
            errors += [f"printing {key}: Cardmarket product {product_id} is gone from the singles list"
                       for key, p in sorted(printings.items())
                       for product_id in p.get("identifiers", {}).get("cardmarketProductIds", [])
                       if product_id not in sold_singles]
        if has_sealed:
            sold_sealed = {p.product_id for p in cardmarket.nonsingles(cache)}
            errors += [f"sealed product {key}: Cardmarket product {product_id} is gone from the non-singles list"
                       for key, p in sorted((products or {}).items())
                       for product_id in p.get("identifiers", {}).get("cardmarketProductIds", [])
                       if product_id not in sold_sealed]
    return errors


def set_art_errors(sets: list[dict], head=net.head_status) -> list[str]:
    """Each release's key art and logo that Riot's CDN no longer serves."""
    items = [(f"set {s['id']} {label}", r[field]["url"])
             for s in sets for r in s.get("releases", [])
             for field, label in (("keyArt", "key art"), ("logo", "logo")) if field in r]
    with ThreadPoolExecutor(IMAGE_WORKERS) as pool:
        statuses = list(pool.map(lambda item: head(item[1]), items))
    return [f"{what}: answers {status or 'nothing'}" for (what, _), status in zip(items, statuses, strict=True) if status is not None]


def image_errors(printings: dict[str, dict], head=net.head_status) -> list[str]:
    items = sorted((pid, p) for pid, p in printings.items() if "image" in p)
    with ThreadPoolExecutor(IMAGE_WORKERS) as pool:
        statuses = list(pool.map(lambda kv: head(kv[1]["image"]), items))
    return [f"printing {pid}: image answers {status or 'nothing'}" for (pid, _), status in zip(items, statuses, strict=True) if status is not None]


def registry_at(ref: str) -> dict:
    """data/uuids.json as git ``ref`` has it; empty at a commit from before the registry existed."""
    return uuids.registry_at(ref)


def release_errors(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict], registry: dict,
                   rules: dict[str, dict] | None = None, translations: dict | None = None,
                   legality_data: tuple[dict, dict] | None = None) -> list[str]:
    """What building the release files would refuse: a record file against its release schema, an id that is not its
    key, Uuids.json that does not describe the records, AllOracles.json, Legality.json, AllRules.json and
    AllTranslations.json against their schemas."""
    if legality_data is None:
        legality_data = legality.load()
    if legality_data is None:
        return ["legality/formats.json or legality/events.json missing"]
    formats_doc, events_doc = legality_data
    as_of = legality.default_as_of(events_doc)
    meta = {**CHECK_META, "date": as_of}

    errors = legality.validate(sets, files, formats_doc, events_doc, as_of=as_of)
    if errors:
        return errors
    flat = rbjson.flatten(sets, files, sealed, legality_data=legality_data, as_of=as_of)
    errors = release_schema.errors(release_schema.documents(flat, meta))
    registry_doc = uuids_file.document(flat, registry, meta)
    if not errors:
        errors = uuids_file.errors(registry_doc, flat)
    if not errors:
        errors = release_schema.oracles_errors({"meta": meta, "data": flat["oracles"]}, registry_doc)
    if not errors:
        errors = release_schema.legality_errors(
            {"meta": meta, "data": legality.document(sets, files, formats_doc, events_doc, as_of)})
    if not errors and rules is not None:
        errors = rbjson.validate_rules(rules, flat["cards"], sets) or release_schema.rules_errors(
            {"meta": meta, "data": rules})
    if not errors and translations is not None:
        errors = (rbjson.validate_translations(translations, flat["cards"], sets)
                  or release_schema.translations_errors({"meta": meta, "data": translations}))
    return errors


def offline_errors(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict], registry: dict,
                   before: dict | None = None, rules: dict[str, dict] | None = None,
                   translations: dict | None = None,
                   legality_data: tuple[dict, dict] | None = None,
                   *, check_decisions: bool = False,
                   sources_doc: dict | None = None) -> list[str]:
    """Every problem found without the network: the data and its references, then every record's UUID against
    ``registry``, then the release files a build would write (including AllOracles.json, Legality.json, AllRules.json
    and AllTranslations.json), optionally curated decision drift and sources.json provenance, then, given an earlier
    registry, any UUID it gave that ``registry`` dropped or changed."""
    errors = rbjson.validate(sets, files, sealed)
    if errors:
        return errors  # what follows assumes valid data
    errors = uuids.errors(files, sealed, registry, sets) or release_errors(
        sets, files, sealed, registry, rules, translations, legality_data)
    if not errors and check_decisions:
        errors = decisions.validate(sets, files, sealed)
    if not errors and sources_doc is not None:
        errors = sources.validate(sources_doc, sets, files, sealed, rules)
    if before is not None:
        errors += uuids.history_errors(before, registry)
    return errors


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--online", action="store_true")
    ap.add_argument("--images", action="store_true")
    ap.add_argument("--since", metavar="REF", help="also check that no id changed or lost its uuid since git REF")
    args = ap.parse_args()
    sets, files, sealed = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed()
    rules, translations, legality_data = rbjson.load_rules(), rbjson.load_translations(), legality.load()
    errors = offline_errors(sets, files, sealed, uuids.load(), registry_at(args.since) if args.since else None,
                            rules, translations, legality_data,
                            check_decisions=True, sources_doc=sources.load())
    if not errors and args.online:
        errors = online_errors(sets, files, args.images, sealed, legality_data, retries=2)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        sys.exit(1)
    n = sum(len(b["cards"]) for b in files.values())
    m = sum(len(c["printings"]) for b in files.values() for c in b["cards"])
    k = sum(len(b["products"]) for b in sealed.values())
    oracles = len({c["oracleId"] for b in files.values() for c in b["cards"]})
    extra = ""
    if rules is not None:
        extra += (f", {len(rules['errata']['entries'])} errata, "
                  f"{len(rules['rulings']['rulings'])} rulings")
    if translations is not None:
        extra += f", {len(translations['oracles'])} translated oracles ({'/'.join(translations['languages'])})"
    if legality_data is not None:
        doc = legality.document(sets, files, *legality_data, legality.default_as_of(legality_data[1]))
        extra += (f", bans: std={len(doc['formats']['standard']['bannedOracleIds'])}/"
                  f"2v2={len(doc['formats']['two_v_two']['bannedOracleIds'])}/"
                  f"kr={len(doc['formats']['korea_standard']['bannedOracleIds'])}")
    print(f"ok: {len(sets)} sets, {oracles} oracles, {n} cards, {m} printings, {k} sealed products{extra}")


if __name__ == "__main__":
    main()
