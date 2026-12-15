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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cardmarket
import gallery
import net
import rbjson
import release_schema
import tcgcsv
import uuids
import uuids_file

# The meta of the files checked here. build.py stamps the real version and date.
CHECK_META = {"version": "0.0.0-dev", "date": "2000-01-01"}
IMAGE_WORKERS = 6


def online_errors(sets: list[dict], files: dict[str, dict], images: bool = False,
                  sealed: dict[str, dict] | None = None) -> list[str]:
    printings = rbjson.flatten(sets, files)["printings"]
    errors: list[str] = []
    english = {e["id"]: e for e in gallery.cards(gallery.fetch("en-us"))}
    for lang in sorted({p["language"] for p in printings.values()}):
        tag = "" if lang == "en" else f"{lang} "
        by_gallery = {p["identifiers"]["galleryId"]: pid for pid, p in printings.items()
                      if p["language"] == lang and p["source"] == "riot-gallery"}
        entries = english if lang == "en" else {e["id"]: e for e in gallery.cards(gallery.fetch(gallery.LOCALE[lang]))}
        errors += [f"printing {pid}: {tag}gallery entry {gid} is gone" for gid, pid in by_gallery.items() if gid not in entries]
        # English lists every entry as a printing; another language only the entries whose image differs
        wanted = {gid for gid, e in entries.items()
                  if lang == "en" or (gid in english and e["cardImage"]["url"] != english[gid]["cardImage"]["url"])}
        errors += [f"{tag}gallery entry {gid} is not in the data: run tools/import_gallery.py" for gid in sorted(wanted - by_gallery.keys())]
    errors += product_errors(printings, rbjson.flatten(sets, files, sealed)["products"])
    errors += cardmarket_errors(printings)
    errors += set_art_errors(sets)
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


def cardmarket_errors(printings: dict[str, dict]) -> list[str]:
    """Each Cardmarket product id the data names that Cardmarket's singles list no longer holds."""
    with tempfile.TemporaryDirectory(prefix="rbjson-online-") as tmp:
        sold = {p.product_id for p in cardmarket.singles(Path(tmp))}
    return [f"printing {key}: Cardmarket product {product_id} is gone from the singles list"
            for key, p in sorted(printings.items())
            for product_id in p.get("identifiers", {}).get("cardmarketProductIds", []) if product_id not in sold]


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
                   rules: dict[str, dict] | None = None, translations: dict | None = None) -> list[str]:
    """What building the release files would refuse: a record file against its release schema, an id that is not its
    key, Uuids.json that does not describe the records, AllRules.json and AllTranslations.json against their schemas."""
    flat = rbjson.flatten(sets, files, sealed)
    errors = release_schema.errors(release_schema.documents(flat, CHECK_META))
    if not errors:
        errors = uuids_file.errors(uuids_file.document(flat, registry, CHECK_META), flat)
    if not errors and rules is not None:
        errors = rbjson.validate_rules(rules, flat["cards"], sets) or release_schema.rules_errors(
            {"meta": CHECK_META, "data": rules})
    if not errors and translations is not None:
        errors = (rbjson.validate_translations(translations, flat["cards"], sets)
                  or release_schema.translations_errors({"meta": CHECK_META, "data": translations}))
    return errors


def offline_errors(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict], registry: dict,
                   before: dict | None = None, rules: dict[str, dict] | None = None,
                   translations: dict | None = None) -> list[str]:
    """Every problem found without the network: the data and its references, then every record's UUID against
    ``registry``, then the release files a build would write (including AllRules.json and AllTranslations.json when
    given), then, given an earlier registry, any UUID it gave that ``registry`` dropped or changed."""
    errors = rbjson.validate(sets, files, sealed)
    if errors:
        return errors  # what follows assumes valid data
    errors = uuids.errors(files, sealed, registry, sets) or release_errors(
        sets, files, sealed, registry, rules, translations)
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
    rules, translations = rbjson.load_rules(), rbjson.load_translations()
    errors = offline_errors(sets, files, sealed, uuids.load(), registry_at(args.since) if args.since else None,
                            rules, translations)
    if not errors and args.online:
        errors = online_errors(sets, files, args.images, sealed)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        sys.exit(1)
    n = sum(len(b["cards"]) for b in files.values())
    m = sum(len(c["printings"]) for b in files.values() for c in b["cards"])
    k = sum(len(b["products"]) for b in sealed.values())
    extra = ""
    if rules is not None:
        extra += (f", {len(rules['errata']['entries'])} errata, "
                  f"{len(rules['rulings']['rulings'])} rulings")
    if translations is not None:
        extra += f", {len(translations['oracles'])} translated oracles ({'/'.join(translations['languages'])})"
    print(f"ok: {len(sets)} sets, {n} cards, {m} printings, {k} sealed products{extra}")


if __name__ == "__main__":
    main()
