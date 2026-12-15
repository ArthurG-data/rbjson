"""Load, validate and flatten rbjson sets and cards."""
from __future__ import annotations

import collections
import json
import re
import unicodedata
import uuid
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
SETS = ROOT / "sets" / "sets.json"
CARDS = ROOT / "data" / "cards"
SEALED = ROOT / "data" / "sealed"
RULES = ROOT / "data" / "rules"
TRANSLATIONS = ROOT / "data" / "translations.json"
LEGALITY = ROOT / "legality"
SCHEMAS = ROOT / "schema"
# The namespace of every rbjson UUID (tools/uuids.py), and of each card's oracleId.
NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/ArthurG-data/rbjson")
# The facts the cards of one oracleId share: a reprint has its own number and printings, and the same rules. Tags are
# left out: the gallery tags a showcase reprint more sparely than its first printing (no region).
ORACLE_FACTS = ("type", "superTypes", "domains", "energy", "power", "might", "mightBonus", "orientation", "layout")

# A promo set's number names the set it reprints (OPP-VEN134 is 134/166), and a stamped version adds a variant
# (OPP-OGN269.metal-best-of). T06+T07 is a double-sided token; T1A001/T1S001 are T1 Worlds champion cards.
NUMBER = re.compile(
    r"^(?P<set>[A-Z0-9]{2,6})-(?P<core>(?:[A-Z]{3})?[0-9]{3}|(?:[A-Z]{3})?SP[0-9]+|T1[AS][0-9]{3}|R[0-9]{2}|T[0-9]{2}(?:\+T[0-9]{2})?)"
    r"(?P<suffix>[a-z*]?)(?:\.(?P<variant>[a-z0-9-]+))?(?:~(?P<lang>[a-z]{2}(?:-[a-z]{2})?))?$"
)


_NOT_SLUG = re.compile(r"[^a-z0-9]+")
_NOT_FOLDED = re.compile(r"[^\w,' ]")


def slug(text: str) -> str:
    """Lowercase letters and digits, each run of anything else a hyphen: "Origins - Booster Display" ->
    "origins-booster-display", "Metal Best Of" -> "metal-best-of"."""
    return _NOT_SLUG.sub("-", text.casefold()).strip("-")


def fold(name: str) -> str:
    """A name as names are compared across sources: casefolded, accents removed, a hyphen a space, punctuation other
    than commas and apostrophes dropped. "Rek’Saí" -> "rek'sai"."""
    s = unicodedata.normalize("NFKD", name.replace("’", "'").replace("-", " "))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(_NOT_FOLDED.sub("", s.casefold()).split())


def oracle_key(card: dict) -> str:
    """What every reprint of a card shares, as Scryfall's oracle_id does: its folded name and subtitle. Ahri,
    Inquisitive in Origins and its stamped promo in OPP are one oracle with two numbers. A champion has one card per
    subtitle, so the subtitle is part of it."""
    return f"{fold(card['name'])}|{fold(card.get('subtitle') or '')}"


def oracle_id(card: dict) -> str:
    """The oracleId a card's oracle gets when it is first seen, uuid5 of its key. After that data/uuids.json holds it
    (tools/uuids.py), so a card that Riot renames keeps the oracleId its reprints carry."""
    return str(uuid.uuid5(NAMESPACE, f"oracle:{oracle_key(card)}"))


def _schema(name: str) -> Draft202012Validator:
    return Draft202012Validator(json.loads((SCHEMAS / name).read_text(encoding="utf-8")), format_checker=FormatChecker())


def language(p: dict) -> str:
    """A printing's language. Absent means English."""
    return p.get("language", "en")


def split_id(printing_id: str) -> tuple[str, str, str]:
    """(set, card number, suffix) of a printing id: OGN-119a -> ("OGN", "OGN-119", "a"). A language mark
    (OGN-119a~ko) is ignored."""
    m = NUMBER.match(printing_id)
    if not m:
        raise ValueError(f"not a printing id: {printing_id}")
    return m["set"], f"{m['set']}-{m['core']}", m["suffix"]


def variant_of(printing_id: str) -> str:
    """The variant in a printing id: OPP-OGN269.metal-best-of -> "metal-best-of", OGN-119a -> ""."""
    m = NUMBER.match(printing_id)
    if not m:
        raise ValueError(f"not a printing id: {printing_id}")
    return m["variant"] or ""


def load_sets() -> list[dict]:
    return json.loads(SETS.read_text(encoding="utf-8"))


def load_cards() -> dict[str, dict]:
    """The card files by stem (set code), in name order."""
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(CARDS.glob("*.json"))}


def load_sealed(sealed_dir: Path = SEALED) -> dict[str, dict]:
    """{set id: file body}, sorted by set id."""
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(sealed_dir.glob("*.json"))}


def load_rules(rules_dir: Path = RULES) -> dict[str, dict] | None:
    """{"rules": ..., "errata": ..., "rulings": ...} from data/rules/, or None when absent."""
    names = ("rules", "errata", "rulings")
    paths = {name: rules_dir / f"{name}.json" for name in names}
    if not all(p.exists() for p in paths.values()):
        return None
    return {name: json.loads(p.read_text(encoding="utf-8")) for name, p in paths.items()}


def validate_rules(rules: dict[str, dict], cards: dict[str, dict], sets: list[dict] | None = None) -> list[str]:
    """Validate data/rules/{rules,errata,rulings}.json against their schemas and cross-check references."""
    errors: list[str] = []
    for name in ("rules", "errata", "rulings"):
        if name not in rules:
            errors.append(f"rules: missing {name}.json")
            continue
        errors += [f"rules/{name}.json: {e.json_path}: {e.message}"
                   for e in _schema(f"{name}.schema.json").iter_errors(rules[name])]
    if errors:
        return errors

    set_ids = {s["id"] for s in sets} if sets is not None else None
    oracle_ids = {c.get("oracleId") or oracle_id(c) for c in cards.values()}

    for name in ("rules", "errata", "rulings"):
        doc_ids = collections.Counter(d["id"] for d in rules[name]["documents"])
        errors += [f"rules/{name}.json: document id {did} is listed {n} times" for did, n in doc_ids.items() if n > 1]
        if set_ids is not None:
            for d in rules[name]["documents"]:
                if "set" in d and d["set"] not in set_ids:
                    errors.append(f"rules/{name}.json: document {d['id']} references unknown set {d['set']}")

    errata_doc_ids = {d["id"] for d in rules["errata"]["documents"]}
    errata_ids: collections.Counter[str] = collections.Counter()
    for e in rules["errata"]["entries"]:
        errata_ids[e["id"]] += 1
        if e["document"] not in errata_doc_ids:
            errors.append(f"rules/errata.json: entry {e['id']} references unknown document {e['document']}")
        if set_ids is not None and "set" in e and e["set"] not in set_ids:
            errors.append(f"rules/errata.json: entry {e['id']} references unknown set {e['set']}")
        if "card" in e:
            if e["card"] not in cards:
                errors.append(f"rules/errata.json: entry {e['id']} references unknown card {e['card']}")
            elif "oracleId" in e and e["oracleId"] != (cards[e["card"]].get("oracleId") or oracle_id(cards[e["card"]])):
                errors.append(f"rules/errata.json: entry {e['id']} oracleId does not match card {e['card']}")
        if "oracleId" in e and e["oracleId"] not in oracle_ids:
            errors.append(f"rules/errata.json: entry {e['id']} references unknown oracleId {e['oracleId']}")
    errors += [f"rules/errata.json: entry id {eid} is listed {n} times" for eid, n in errata_ids.items() if n > 1]

    ruling_doc_ids = {d["id"] for d in rules["rulings"]["documents"]}
    ruling_ids: collections.Counter[str] = collections.Counter()
    for r in rules["rulings"]["rulings"]:
        ruling_ids[r["id"]] += 1
        if r["document"] not in ruling_doc_ids:
            errors.append(f"rules/rulings.json: ruling {r['id']} references unknown document {r['document']}")
        for cnum in r.get("cards", []):
            if cnum not in cards:
                errors.append(f"rules/rulings.json: ruling {r['id']} references unknown card {cnum}")
        for oid in r.get("oracleIds", []):
            if oid not in oracle_ids:
                errors.append(f"rules/rulings.json: ruling {r['id']} references unknown oracleId {oid}")
    errors += [f"rules/rulings.json: ruling id {rid} is listed {n} times" for rid, n in ruling_ids.items() if n > 1]
    return errors


def load_translations(path: Path = TRANSLATIONS) -> dict | None:
    """data/translations.json, or None when absent."""
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def validate_translations(translations: dict, cards: dict[str, dict], sets: list[dict] | None = None) -> list[str]:
    """Validate data/translations.json against its schema and cross-check set codes and oracleIds."""
    errors = [f"translations.json: {e.json_path}: {e.message}"
              for e in _schema("translations.schema.json").iter_errors(translations)]
    if errors:
        return errors
    if sets is not None:
        set_ids = {s["id"] for s in sets}
        for sid in translations["sets"]:
            if sid not in set_ids:
                errors.append(f"translations.json: sets.{sid} is not a set in sets.json")
    oracle_ids = {c.get("oracleId") or oracle_id(c) for c in cards.values()}
    for oid in translations["oracles"]:
        if oid not in oracle_ids:
            errors.append(f"translations.json: oracles.{oid} is not an oracleId in cards")
    return errors


def dump(path: Path, body: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def validate(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict] | None = None) -> list[str]:
    """Every problem found offline, one message each. Empty when the data is valid."""
    sealed = sealed or {}
    errors = _schema_errors(sets, files, sealed)
    if errors:
        return errors  # the checks below assume the documents have the right shape
    set_ids = collections.Counter(s["id"] for s in sets)
    releases = {s["id"]: {r["language"] for r in s["releases"]} for s in sets}
    printing_ids: dict[str, str] = {}
    product_owner: dict[int, str] = {}
    cardmarket_owner: dict[int, str] = {}
    errors += _set_errors(sets, set_ids)
    errors += _card_errors(files, set_ids)
    errors += _printing_errors(files, releases, printing_ids)
    errors += _owner_errors(files, sets, product_owner, cardmarket_owner)
    errors += _oracle_errors(files)
    errors += _sealed_errors(sealed, set_ids, set(printing_ids), product_owner, cardmarket_owner)
    return errors


def _oracle_errors(files: dict[str, dict]) -> list[str]:
    """Cards that share an oracleId and differ on a fact both state: two cards would be one card in the release."""
    errors = []
    first: dict[str, dict] = {}
    for _, card in _cards(files):
        other = first.setdefault(card.get("oracleId") or oracle_id(card), card)
        for field in ORACLE_FACTS:
            if other is not card and field in card and field in other and card[field] != other[field]:
                errors.append(f"card {card['number']}: shares its oracleId with "
                              f"{other['number']} but has {field} {card[field]!r}, not {other[field]!r}")
    return errors


def _cards(files: dict[str, dict]):
    """(file stem, card) for every card, in file order."""
    for stem, body in files.items():
        for card in body["cards"]:
            yield stem, card


def _schema_errors(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict]) -> list[str]:
    errors = [f"sets.json: {e.json_path}: {e.message}" for e in _schema("sets.schema.json").iter_errors(sets)]
    for folder, schema, bodies in (("cards", "cards.schema.json", files), ("sealed", "sealed.schema.json", sealed)):
        validator = _schema(schema)
        for stem, body in bodies.items():
            errors += [f"{folder}/{stem}.json: {e.json_path}: {e.message}" for e in validator.iter_errors(body)]
    return errors


def _set_errors(sets: list[dict], set_ids: collections.Counter) -> list[str]:
    errors = [f"sets.json: set {s} is listed {n} times" for s, n in set_ids.items() if n > 1]
    for s in sets:
        langs = collections.Counter(r["language"] for r in s["releases"])
        errors += [f"sets.json: set {s['id']} has {n} {lang} releases" for lang, n in langs.items() if n > 1]
        if s["type"] not in ("promo", "box") and s.get("cardDataStatus") != "sealed_only" and "collectorNumberMax" not in s:
            errors.append(f"sets.json: set {s['id']} needs collectorNumberMax: only a promo, box, or sealed_only set has no size of its own")
        if "parent" in s and (s["parent"] == s["id"] or s["parent"] not in set_ids):
            errors.append(f"sets.json: set {s['id']}: parent {s['parent']} is not a set")
    return errors


def _card_errors(files: dict[str, dict], set_ids: collections.Counter) -> list[str]:
    """Where each card is filed, and its names and subtitles in each language."""
    errors = [f"cards/{stem}.json: {stem} is not a set in sets.json" for stem in files if stem not in set_ids]
    numbers: collections.Counter[str] = collections.Counter()
    for stem, card in _cards(files):
        number = card["number"]
        numbers[number] += 1
        if number.split("-", 1)[0] != stem:
            errors.append(f"cards/{stem}.json: card {number} belongs in cards/{number.split('-', 1)[0]}.json")
        card_langs = {language(p) for p in card["printings"]}
        for field in ("names", "subtitles", "texts", "effects"):
            for lang in card.get(field, {}):
                if lang not in card_langs:
                    errors.append(f"card {number}: {field} has a {lang} entry but no printing in {lang}")
        for plural, singular in (("names", "name"), ("subtitles", "subtitle"), ("texts", "text"), ("effects", "effect")):
            if plural in card and card[plural].get("en", card.get(singular)) != card.get(singular):
                errors.append(f"card {number}: {plural}.en must be the card's {singular}")
    return errors + [f"card {n} is listed {c} times" for n, c in numbers.items() if c > 1]


def _printing_errors(files: dict[str, dict], releases: dict[str, set[str]], printing_ids: dict[str, str]) -> list[str]:
    """Each printing's id against its fields, its card and its language. Fills ``printing_ids`` with {printing id:
    card number}."""
    errors: list[str] = []
    gallery_ids: dict[tuple[str, str], str] = {}
    for stem, card in _cards(files):
        number = card["number"]
        ids_of_card = {p["id"] for p in card["printings"]}
        for p in card["printings"]:
            pid = p["id"]
            if pid in printing_ids:
                errors.append(f"printing {pid} is listed twice ({printing_ids[pid]} and {number})")
            printing_ids[pid] = number
            _, owner, suffix = split_id(pid)
            if owner != number:
                errors.append(f"printing {pid} is filed under card {number}")
            if p.get("suffix", "") != suffix:
                errors.append(f"printing {pid}: suffix field must be {suffix!r}, not {p.get('suffix', '')!r}")
            if p.get("variant", "") != variant_of(pid):
                errors.append(f"printing {pid}: variant field must be {variant_of(pid)!r}")
            lang = language(p)
            if pid.partition("~")[2] != ("" if lang == "en" else lang):
                errors.append(f"printing {pid}: a printing in {lang} has the id mark ~{lang}, and English has none")
            elif lang != "en" and pid.partition("~")[0] not in ids_of_card:
                errors.append(f"printing {pid}: its English printing {pid.partition('~')[0]} does not exist")
            if stem in releases and lang not in releases[stem]:
                errors.append(f"printing {pid}: set {stem} has no {lang} release")
            if lang != "en" and (p["identifiers"].get("cardmarketProductIds") or "cardmarketMetacardId" in p["identifiers"]):
                errors.append(f"printing {pid}: Cardmarket products are matched to English printings, so a {lang} printing has none")
            if "cardmarketMetacardId" in p["identifiers"] and not p["identifiers"].get("cardmarketProductIds"):
                errors.append(f"printing {pid}: cardmarketMetacardId requires cardmarketProductIds")
            if lang != "en" and ("tcgplayer" in p or p["identifiers"].get("tcgplayerProductIds")):
                errors.append(f"printing {pid}: TCGplayer sells English cards, so a {lang} printing has no TCGplayer data")
            if lang != "en" and "finishes" in p and not p.get("finishesInferred"):
                errors.append(f"printing {pid}: a {lang} printing's finishes must be marked finishesInferred")
            if p.get("finishesInferred") and "finishes" not in p:
                errors.append(f"printing {pid}: finishesInferred says how finishes were found, and it has none")
            if "imageSource" in p and ("image" not in p or p["source"] == "riot-gallery"):
                errors.append(f"printing {pid}: imageSource credits an image the printing does not borrow: a gallery printing shows Riot's")
            if "image" not in p:
                if p.get("imageStatus", "missing") != "missing":
                    errors.append(f"printing {pid}: imageStatus must be 'missing' when image is absent")
                if "imageUris" in p:
                    errors.append(f"printing {pid}: imageUris cannot be present when image is absent")
            else:
                if p.get("imageStatus") == "missing":
                    errors.append(f"printing {pid}: imageStatus cannot be 'missing' when image is present")
                if "imageUris" in p:
                    primary_key = "tcgplayer" if p.get("imageSource") == "tcgplayer" else "riot"
                    if p["imageUris"].get(primary_key) != p["image"]:
                        errors.append(f"printing {pid}: imageUris.{primary_key} must match image")
            if ("tcgplayer" in p) != bool(p["identifiers"].get("tcgplayerProductIds")):
                errors.append(f"printing {pid}: tcgplayer and identifiers.tcgplayerProductIds come together")
            if p["source"] != "riot-gallery":
                if not p["identifiers"].get("tcgplayerProductIds"):
                    errors.append(f"printing {pid}: a printing the gallery does not list needs its TCGplayer product")
                continue
            gid = p["identifiers"]["galleryId"]
            if (lang, gid) in gallery_ids:
                errors.append(f"gallery entry {gid} is on {gallery_ids[lang, gid]} and {pid}")
            gallery_ids[lang, gid] = pid
            if p["identifiers"]["publicCode"].split("/")[0] != pid.partition("~")[0]:
                errors.append(f"printing {pid}: publicCode {p['identifiers']['publicCode']} names another printing")
    return errors


def _owner_errors(files: dict[str, dict], sets: list[dict], product_owner: dict[int, str],
                  cardmarket_owner: dict[int, str] | None = None) -> list[str]:
    """A TCGplayer or Cardmarket product on one printing only, and a Cardmarket expansion or TCGplayer group on one set. Fills
    ``product_owner`` and ``cardmarket_owner`` for the sealed check."""
    errors: list[str] = []
    if cardmarket_owner is None:
        cardmarket_owner = {}
    for _, card in _cards(files):
        for p in card["printings"]:
            for owners, key, shop in ((product_owner, "tcgplayerProductIds", "TCGplayer"),
                                      (cardmarket_owner, "cardmarketProductIds", "Cardmarket")):
                for product_id in p["identifiers"].get(key, []):
                    if product_id in owners:
                        errors.append(f"{shop} product {product_id} is on {owners[product_id]} and {p['id']}")
                    owners[product_id] = p["id"]
    for field, shop, what in (("cardmarketExpansionIds", "Cardmarket", "expansion"), ("tcgplayerGroupIds", "TCGplayer", "group")):
        owner: dict[int, str] = {}
        for s in sets:
            for n in s.get(field, []):
                if n in owner:
                    errors.append(f"sets.json: {shop} {what} {n} is on {owner[n]} and {s['id']}")
                owner[n] = s["id"]
    return errors


def _sealed_errors(sealed: dict[str, dict], set_ids, printing_ids: set[str], product_owner: dict[int, str],
                   cardmarket_owner: dict[int, str] | None = None) -> list[str]:
    errors = []
    if cardmarket_owner is None:
        cardmarket_owner = {}
    products = collections.Counter(p["id"] for body in sealed.values() for p in body["products"])
    errors += [f"sealed product id {i} is used {n} times" for i, n in products.items() if n > 1]
    for stem, body in sealed.items():
        for p in body["products"]:
            where = f"sealed/{stem}.json: {p['id']}"
            if p["set"] != stem:
                errors.append(f"{where}: filed under {stem} but its set is {p['set']}")
            if p["set"] not in set_ids:
                errors.append(f"{where}: set {p['set']} is not in sets.json")
            for owners, key, shop in ((product_owner, "tcgplayerProductIds", "TCGplayer"),
                                      (cardmarket_owner, "cardmarketProductIds", "Cardmarket")):
                for product_id in p.get("identifiers", {}).get(key, []):
                    if product_id in owners:
                        errors.append(f"{shop} product {product_id} is on {owners[product_id]} and {p['id']}")
                    owners[product_id] = p["id"]
            contents = p["contents"]
            seen_sealed: set[str] = set()
            for item in contents.get("sealed", []):
                if item["product"] not in products or item["product"] == p["id"]:
                    errors.append(f"{where}: holds {item['product']}, which is not another sealed product")
                if item["product"] in seen_sealed:
                    errors.append(f"{where}: lists sealed product {item['product']} more than once")
                seen_sealed.add(item["product"])
            seen_cards: set[str] = set()
            for item in contents.get("cards", []):
                if item["printing"] not in printing_ids:
                    errors.append(f"{where}: holds printing {item['printing']}, which does not exist")
                if item["printing"] in seen_cards:
                    errors.append(f"{where}: lists printing {item['printing']} more than once")
                seen_cards.add(item["printing"])
            for item in contents.get("pool", []):
                if item["set"] not in set_ids:
                    errors.append(f"{where}: pool set {item['set']} is not in sets.json")
            if p["contentsStatus"] == "unknown" and any(contents.values()):
                errors.append(f"{where}: lists contents but says contentsStatus unknown")
            if p["contentsStatus"] == "complete":
                if not any(contents.values()):
                    errors.append(f"{where}: says contentsStatus complete but lists no contents")
                elif any("count" not in i for k in ("sealed", "cards", "pool", "other") for i in contents.get(k, [])):
                    errors.append(f"{where}: complete contents need a count on every item")
    return errors


_VARIANT_PROMO_TYPES: dict[str, tuple[str, ...]] = {
    "metal-best-of": ("metal", "best_of"),
    "metal-prize-wall": ("metal", "prize_wall"),
    "champion": ("champion",),
    "top-8": ("top_8",),
    "gg-ez": ("gg_ez",),
    "full-art": ("full_art",),
    "launch-exclusive": ("launch_exclusive",),
    "fist-bump-promo": ("fist_bump",),
    "oversized": ("oversized",),
    "serial-numbered": ("serialized",),
}

_SET_PROMO_TYPES: dict[str, tuple[str, ...]] = {
    "OPP": ("organized_play",),
    "PR": ("promo",),
    "JDG": ("judge",),
    "RWB": ("worlds",),
    "SGN": ("collector_box",),
    "T12025": ("worlds",),
    "GRFT": ("bundle",),
    "RXKDA": ("collector_box",),
}

_TOKEN_CORE = re.compile(r"^T\d+(?:\+T\d+)?$")
_TREATMENT_FIELDS = (
    "promoTypes",
    "isOvernumbered",
    "isAlternateArt",
    "isSigned",
    "isFullArt",
    "isOversized",
    "frameEffects",
)


def image_status(printing: dict) -> str:
    """Scryfall-style image status for a printing: official, highres_scan, placeholder, or missing."""
    if "imageStatus" in printing:
        return printing["imageStatus"]
    if "image" not in printing:
        return "missing"
    if printing.get("imageSource") == "tcgplayer":
        return "highres_scan"
    return "official"


def image_uris(printing: dict) -> dict[str, str] | None:
    """Provider-keyed image URIs for a printing, or None when no image exists."""
    if "imageUris" in printing:
        return dict(printing["imageUris"])
    if "image" not in printing:
        return None
    if printing.get("imageSource") == "tcgplayer":
        return {"tcgplayer": printing["image"]}
    return {"riot": printing["image"]}


def card_layout(card: dict) -> str:
    """Scryfall-style layout classification for a card."""
    if "layout" in card:
        return card["layout"]
    if "//" in card.get("name", "") or card.get("faces"):
        return "double_faced_token"
    core = card["number"].split("-", 1)[1] if "-" in card.get("number", "") else ""
    if card.get("type") == "token" or "token" in card.get("superTypes", []) or _TOKEN_CORE.match(core):
        return "token"
    if card.get("type") == "battlefield":
        return "battlefield"
    return "normal"


def printing_treatments(set_entry: dict | None, card: dict, printing: dict) -> dict:
    """Compute canonical Scryfall-style visual and promo treatment fields for one printing."""
    set_id = set_entry["id"] if set_entry is not None else card["number"].split("-", 1)[0]
    core = card["number"].split("-", 1)[1] if "-" in card["number"] else ""
    suffix = printing.get("suffix", "")
    variant = printing.get("variant", "")
    cmax = set_entry.get("collectorNumberMax") if set_entry is not None else None
    is_token = card_layout(card) in ("token", "double_faced_token")

    is_overnumbered = (
        set_entry is not None
        and set_entry.get("type") == "booster"
        and cmax is not None
        and core.isdigit()
        and printing["collectorNumber"] > cmax
    )
    is_alternate_art = bool(suffix) and suffix.isalpha()
    is_signed = suffix == "*" or (set_id == "T12025" and core.startswith("T1S"))
    is_oversized = variant == "oversized" or "oversized" in variant.split("-")
    is_full_art = (
        variant == "full-art"
        or is_overnumbered
        or is_signed
        or (not is_token and printing.get("rarity") == "showcase")
    )

    promos: set[str] = set(_SET_PROMO_TYPES.get(set_id, ()))
    if variant in _VARIANT_PROMO_TYPES:
        promos.update(_VARIANT_PROMO_TYPES[variant])
    elif variant:
        for slug_part, tags in _VARIANT_PROMO_TYPES.items():
            if slug_part in variant:
                promos.update(tags)
    if "SP" in core:
        promos.add("special_promo")
    if is_signed:
        promos.add("signed")
    if is_oversized:
        promos.add("oversized")

    effects: set[str] = set()
    if is_overnumbered:
        effects.add("overnumbered")
    if not is_token and printing.get("rarity") == "showcase":
        effects.add("showcase")
    if is_signed:
        effects.add("signed")
    if "metal" in promos:
        effects.add("metal")
    if is_full_art:
        effects.add("full_art")
    if "serialized" in promos:
        effects.add("serialized")

    out: dict = {}
    if promos:
        out["promoTypes"] = sorted(promos)
    out["isOvernumbered"] = is_overnumbered
    out["isAlternateArt"] = is_alternate_art
    out["isSigned"] = is_signed
    out["isFullArt"] = is_full_art
    out["isOversized"] = is_oversized
    if effects:
        out["frameEffects"] = sorted(effects)
    return out


def stamp_treatments(files: dict[str, dict], sets: list[dict]) -> None:
    """Stamp canonical card layout and printing treatment fields across ``files`` in place."""
    sets_by_id = {s["id"]: s for s in sets}
    for stem, body in files.items():
        set_entry = sets_by_id.get(stem)
        for card in body["cards"]:
            if "layout" not in card:
                rebuilt = {}
                for k, v in card.items():
                    if k == "printings":
                        rebuilt["layout"] = card_layout(card)
                    rebuilt[k] = v
                card.clear()
                card.update(rebuilt)
            for p in card["printings"]:
                for k in _TREATMENT_FIELDS:
                    p.pop(k, None)
                p.update(printing_treatments(set_entry, card, p))


def flatten(sets: list[dict], files: dict[str, dict], sealed: dict[str, dict] | None = None, *,
            legality_data: tuple[dict, dict] | None = None, as_of: str | None = None) -> dict[str, dict]:
    """The release shape: sets, cards, printings, sealed products and oracles each keyed by id, every card carrying its
    number as id and every printing its set, card and card's oracleId. When legality data is available (passed or loaded
    from legality/), every oracle, card and printing also carries isTournamentLegal and Scryfall-style legalities."""
    import legality

    sets_by_id = {s["id"]: s for s in sets}
    out_sets: dict[str, dict] = {}
    for s in sets:
        sid = s["id"]
        set_cards = files.get(sid, {}).get("cards", [])
        set_printings = [p for c in set_cards for p in c["printings"]]
        langs = sorted({language(p) for p in set_printings}) if set_printings else sorted(
            {r["language"] for r in s.get("releases", [])}
        )
        out_sets[sid] = {
            **s,
            "cardCount": len(set_cards),
            "printingCount": len(set_printings),
            "languages": langs,
        }

    cards: dict[str, dict] = {}
    printings: dict[str, dict] = {}
    if legality_data is None:
        legality_data = legality.load()
    if legality_data is not None:
        formats_doc, events_doc = legality_data
        effective_as_of = as_of or legality.default_as_of(events_doc)
        oracle_leg, card_leg, printing_leg = legality.compute_legalities(sets, files, formats_doc, events_doc, effective_as_of)
        oracles = legality.build_oracles(sets, files, oracle_leg)
    else:
        card_leg, printing_leg, oracles = {}, {}, {}

    for body in files.values():
        for card in body["cards"]:
            facts = {"id": card["number"], **{k: v for k, v in card.items() if k != "printings"}}
            facts["set"] = card["number"].split("-", 1)[0]
            facts.setdefault("oracleId", oracle_id(card))
            facts.setdefault("layout", card_layout(card))
            facts["printings"] = [p["id"] for p in card["printings"]]
            if card["number"] in card_leg:
                facts["isTournamentLegal"], facts["legalities"] = card_leg[card["number"]]
            cards[card["number"]] = facts
            set_entry = sets_by_id.get(facts["set"])
            for p in card["printings"]:
                treatments = printing_treatments(set_entry, card, p)
                base_p = {k: v for k, v in p.items() if k != "language" and k not in _TREATMENT_FIELDS}
                rec = {"number": card["number"], "set": facts["set"], "language": language(p),
                       "oracleId": facts["oracleId"],
                       **base_p,
                       **treatments,
                       "imageStatus": image_status(p),
                       "finishesKnown": "finishes" in p}
                uris = image_uris(p)
                if uris is not None:
                    rec["imageUris"] = uris
                if p["id"] in printing_leg:
                    rec["isTournamentLegal"], rec["legalities"] = printing_leg[p["id"]]
                printings[p["id"]] = rec
    products = {p["id"]: p for body in (sealed or {}).values() for p in body["products"]}
    return {"sets": out_sets, "cards": cards, "printings": printings, "products": products, "oracles": oracles}
