"""Put TCGplayer's product ids and finishes on the printings, from TCGCSV category 89.

    uv run python tools/import_tcgcsv.py [--refresh]

TCGplayer sells one product per printed code, and its groups are the sets: a group's abbreviation is the set
code (OGN) and a product's Number is the printed code without it (119a/298, R04a, T01 // T02). So a product
joins its printing by set code and number, with no image comparison. A product is matched in a group whose
abbreviation is a set in sets/sets.json.

A product whose number the gallery does not list is minted as a printing with source tcgplayer, so runes, signatures
and double-sided tokens exist. Riot's gallery omits them, and it omits the promotional groups (PR, OPP, JDG), which
sell stamped copies. A promo product's number repeats across sets and across stamps, so its printing id names both:
Sett, The Boss (Metal) (Best Of) at 269/298 in OPP is OPP-OGN269.metal-best-of, on card OPP-OGN269. A rune that names
its set ("Calm Rune (Vendetta)", R02b) is that set's printing, VEN-R02b. A minted card copies its facts from the card
it reprints: the number it names, else another card with its name and subtitle. A rerun removes every minted printing
first and mints them again, so this tool owns them outright. Two products of different names on one minted id go to
review, and so does a product whose name is not the card already at its number: TCGplayer lists Jarvan IV at 179*/167,
which is Aphelios's number, so Jarvan IV's product goes to review and Aphelios keeps the printing. A stamped
printing TCGplayer has never priced takes the finish every priced printing of that stamp has, and STAMP_FINISHES states
it for a stamp TCGplayer has never priced at all; finishesInferred says so.

A printing rbjson minted has no gallery image, so it takes its TCGplayer product's image, from TCGplayer's CDN, with
imageSource "tcgplayer" as the credit. data/tcgplayer_images.json records the products whose image TCGplayer serves.

A printing's finishes are the price sub-types TCGplayer has ever priced its product in (Normal is nonfoil, Foil
is foil). TCGplayer drops a sub-type's price row while it has no price, so data/tcgplayer_finishes.json records
every finish seen per product, and a finish stays once seen.

What could not be settled goes to review/tcgplayer-89.json: a single with no number or an oversized one, a promo whose
number has no set to name, and the products of the groups that were not matched.
"""
from __future__ import annotations

import argparse
import collections
import json
import re
from typing import NamedTuple

import net
import rbjson
import tcgcsv

CACHE = rbjson.ROOT / ".cache" / "tcgcsv"
FINISH_RECORD = rbjson.ROOT / "data" / "tcgplayer_finishes.json"
# The products whose image TCGplayer's CDN was seen to serve. Many products have none (the CDN answers 403 at every
# size, whatever TCGCSV's imageCount says), so a product is probed once and kept here when it has one.
IMAGE_RECORD = rbjson.ROOT / "data" / "tcgplayer_images.json"
IMAGE_URL = "https://tcgplayer-cdn.tcgplayer.com/product/{}_in_1000x1000.jpg"
IMAGE_SOURCE = "tcgplayer"
REVIEW = rbjson.ROOT / "review" / "tcgplayer-89.json"
MATCH = "number"
MINTED = "minted"
SOURCE = "tcgplayer"
RARITIES = frozenset({"common", "uncommon", "rare", "epic", "showcase"})
FALLBACK_RARITY = "showcase"
# TCGplayer lists all 37 Metal Best Of products and has priced none. Face to Face Games sells them as Foil, and its
# non-foil Metal listings are the Prize Wall copies, which TCGplayer prices as Normal.
STAMP_FINISHES = {"metal-best-of": {"foil"}}

# Verified overrides for the 3 TCGplayer products whose number field is missing or misprinted in TCGCSV.
PRODUCT_OVERRIDES: dict[int, dict[str, str]] = {
    # TCGplayer lists Jarvan IV, Exemplar of Demacia (Signature) with typo 179*/167 (Aphelios's number);
    # Exemplar of Demacia is RAD-176 and RAD-176* is the only missing signature in RAD-168..176.
    724641: {"number": "176*/167"},
    # TCGplayer lists Origins Buff token with number=null.
    653117: {"number": "T01"},
    # TCGplayer lists Fist Bump Promo double-sided Buff token with number=null.
    663004: {"number": "T01", "variant": "fist-bump-promo"},
}

# Official token face definitions for faces that do not appear as standalone single-sided gallery tokens
# (verified against official Riot card reminder text in data/cards/).
EXTRA_TOKEN_FACES: dict[str, dict] = {
    "Bomb": {
        "name": "Bomb",
        "type": "gear",
        "superTypes": ["token"],
        "domains": ["colorless"],
        "text": "[Deploy]\nWhen I die, deal 2 to an enemy here and kill your other Bombs here.",
        "keywords": ["Deploy"],
        "orientation": "portrait",
    },
    "Empowered": {
        "name": "Empowered",
        "type": "token",
        "superTypes": ["token"],
        "domains": ["colorless"],
        "orientation": "portrait",
    },
    "Mech": {
        "name": "Mech",
        "type": "unit",
        "superTypes": ["token"],
        "domains": ["colorless"],
        "might": 3,
        "tags": ["Mech"],
        "orientation": "portrait",
    },
    "Sand Soldier": {
        "name": "Sand Soldier",
        "type": "unit",
        "superTypes": ["token"],
        "domains": ["colorless"],
        "might": 2,
        "tags": ["Sand Soldier"],
        "orientation": "portrait",
    },
    "Shadow Clone": {
        "name": "Shadow Clone",
        "type": "unit",
        "superTypes": ["token"],
        "domains": ["colorless"],
        "might": 0,
        "text": 'When I attack, you may banish a unit from your trash. If you do, give me [Assault 4] this turn.',
        "keywords": ["Assault"],
        "orientation": "portrait",
    },
    "Tentacle": {
        "name": "Tentacle",
        "type": "unit",
        "superTypes": ["token"],
        "domains": ["colorless"],
        "might": 1,
        "tags": ["Bilgewater"],
        "orientation": "portrait",
    },
}

_NUMBER = re.compile(
    r"^(?P<core>[0-9]{3}|SP[0-9]+|T1[AS]\s*[0-9]{3}|R[0-9]{2}|T[0-9]{2})(?P<suffix>[a-z*]?)(?:/(?P<total>[0-9]+))?$"
)
_TOKEN_PAIR = re.compile(r"^(T[0-9]{2}) // (T[0-9]{2})$")
_TOKEN_CORE = re.compile(r"^T[0-9]{2}(?:\+T[0-9]{2})?$")
_TAG = re.compile(r"\s*\(([^()]*)\)")
# Tags that say nothing about which printing this is: the number's own prefix/suffix already tells them apart.
_NOTE_TAGS = frozenset({
    "alternate art",
    "signature",
    "t1 worlds champion player bundle",
    "t1 worlds champion signature edition bundle",
})
# Parenthetical tags on non-promo sets (booster, starter, box) that distinguish a separate printing variant.
_NON_PROMO_VARIANT_TAGS = frozenset({"oversized", "serial numbered"})


class Plan(NamedTuple):
    """Where one product belongs: its printing id, the card number that holds it, and what a minted printing needs."""
    printing_id: str
    card_number: str
    set_code: str
    collector_number: int
    suffix: str
    variant: str
    base_number: str | None
    name: str


def _folded(text: str) -> str:
    """A name with only its letters and digits, for comparing a product's name with a card's."""
    return rbjson.slug(text).replace("-", "")


def _digits(core: str) -> int:
    head = core.split("+")[0]
    if head.startswith(("T1A", "T1S")):
        head = head[3:]
    return int(re.sub(r"[^0-9]", "", head))


def plan_product(product, set_entry: dict, set_of_size: dict[int, str], set_of_name: dict[str, str]) -> Plan | None:
    """The printing a product names, or None when its number or tags do not say (no number, a promo whose total is
    no set's size)."""
    override = PRODUCT_OVERRIDES.get(product.product_id, {})
    number = (override.get("number") or product.number or "").strip()
    pair = _TOKEN_PAIR.match(number)
    m = _NUMBER.match(number)
    if not pair and not m:
        return None
    core = "+".join(sorted(pair.groups())) if pair else re.sub(r"\s+", "", m["core"])
    suffix = "" if pair else m["suffix"]
    tags = _TAG.findall(product.name)
    name = _TAG.sub("", product.name).strip()
    code, prefix, variant, base = set_entry["id"], "", override.get("variant", ""), None
    total = int(m["total"]) if m and m["total"] else None
    if set_entry["type"] == "promo":
        named = [set_of_name[t] for t in tags if t in set_of_name]
        if named and core.startswith("R"):
            # "Calm Rune (Vendetta) (Metal)" is a stamp on the rune, which is not the set's own printing.
            if [t for t in tags if t not in set_of_name and t != f"{core}{suffix}"]:
                return None
            code = named[0]
        else:
            if total is not None:
                if total not in set_of_size:
                    return None
                prefix = set_of_size[total]
                base = f"{prefix}-{core}"
            elif core[0].isdigit():
                return None
            if not variant:
                kept = [t for t in tags if t.casefold() not in _NOTE_TAGS and t != f"{core}{suffix}" and t not in set_of_name]
                variant = rbjson.slug(" ".join(kept))
    else:
        if total is not None and total in set_of_size and set_of_size[total] != code:
            base = f"{set_of_size[total]}-{core}"
        if not variant:
            kept = [t for t in tags if t.casefold() in _NON_PROMO_VARIANT_TAGS]
            variant = rbjson.slug(" ".join(kept))
    tail = f".{variant}" if variant else ""
    return Plan(f"{code}-{prefix}{core}{suffix}{tail}", f"{code}-{prefix}{core}", code, _digits(core), suffix, variant, base, name)


def _split_name(name: str) -> tuple[str, str | None]:
    """ "Sett, The Boss" is the card Sett with the subtitle The Boss. A double-sided token keeps its whole name."""
    if "//" in name or ", " not in name:
        return name, None
    head, _, tail = name.partition(", ")
    return head, tail


def _infer_stamp_finishes(printings: dict[str, dict]) -> int:
    """Give an unpriced stamped printing the finish of its stamp, when every priced printing of the stamp agrees.
    Returns how many printings gained one."""
    seen: dict[str, set[str]] = collections.defaultdict(set, {k: set(v) for k, v in STAMP_FINISHES.items()})
    for p in printings.values():
        if p.get("variant") and p.get("finishes"):
            seen[p["variant"]].update(p["finishes"])
    inferred = 0
    for p in printings.values():
        found = seen.get(p.get("variant", ""), set())
        if p.get("variant") and not p.get("finishes") and len(found) == 1:
            p["finishes"] = sorted(found)
            p["finishesInferred"] = True
            inferred += 1
    return inferred


def _infer_remaining_finishes(files: dict[str, dict], sets: list[dict]) -> int:
    """Infer finishes for unpriced booster tokens, unpriced suffix-consensus promos, and non-English twins.

    All inferred finishes are marked ``finishesInferred: True``. Returns how many printings gained finishes.
    """
    sets_by_id = {s["id"]: s for s in sets}
    inferred = 0

    # 1. Single-sided gallery tokens (e.g. UNL-T01..T08, VEN-T04) are printed as faces of their set's double-sided
    #    token cards (e.g. UNL-T01+T05, VEN-T01+T04); infer their finishes from the priced DFCs carrying that face.
    for body in files.values():
        face_finishes: dict[str, set[str]] = collections.defaultdict(set)
        for card in body["cards"]:
            core = card["number"].split("-", 1)[1]
            if "+" not in core:
                continue
            parts = core.split("+")
            for p in card["printings"]:
                if rbjson.language(p) == "en" and p.get("finishes"):
                    for part in parts:
                        face_finishes[part].update(p["finishes"])
        for card in body["cards"]:
            core = card["number"].split("-", 1)[1]
            if core not in face_finishes:
                continue
            for p in card["printings"]:
                if rbjson.language(p) == "en" and not p.get("finishes") and not p.get("variant"):
                    p["finishes"] = sorted(face_finishes[core])
                    p["finishesInferred"] = True
                    inferred += 1

    # 2. Unpriced promo printings without a variant slug whose (set, suffix) peers all share one finish (e.g. PR *a).
    promo_suffix_finishes: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
    for stem, body in files.items():
        if sets_by_id.get(stem, {}).get("type") != "promo":
            continue
        for card in body["cards"]:
            for p in card["printings"]:
                if rbjson.language(p) == "en" and p.get("finishes") and p.get("suffix") and not p.get("variant"):
                    promo_suffix_finishes[(stem, p["suffix"])].update(p["finishes"])
    for stem, body in files.items():
        if sets_by_id.get(stem, {}).get("type") != "promo":
            continue
        for card in body["cards"]:
            for p in card["printings"]:
                if rbjson.language(p) == "en" and not p.get("finishes") and p.get("suffix") and not p.get("variant"):
                    found = promo_suffix_finishes.get((stem, p["suffix"]), set())
                    if len(found) == 1:
                        p["finishes"] = sorted(found)
                        p["finishesInferred"] = True
                        inferred += 1

    # 3. Non-English printings inherit their English twin's finishes with finishesInferred: True.
    for body in files.values():
        for card in body["cards"]:
            en_by_id = {p["id"]: p for p in card["printings"] if rbjson.language(p) == "en"}
            for p in card["printings"]:
                if rbjson.language(p) == "en" or p.get("finishes"):
                    continue
                twin = en_by_id.get(p["id"].partition("~")[0])
                if twin and twin.get("finishes"):
                    p["finishes"] = list(twin["finishes"])
                    p["finishesInferred"] = True
                    inferred += 1

    return inferred


def _remove_minted(files: dict[str, dict]) -> None:
    """Drop the printings an earlier run minted, and any card or file left with none."""
    for stem in list(files):
        body = files[stem]
        for card in body["cards"]:
            card["printings"] = [p for p in card["printings"] if p.get("source") != SOURCE]
        body["cards"] = [c for c in body["cards"] if c["printings"]]
        if not body["cards"]:
            del files[stem]


def _token_face_from_card(card: dict) -> dict:
    face: dict = {"name": card["name"], "type": card.get("type", "token")}
    for k in ("superTypes", "domains", "might", "tags", "text", "keywords", "orientation"):
        if k in card:
            face[k] = card[k]
    face.setdefault("superTypes", ["token"])
    face.setdefault("domains", ["colorless"])
    face.setdefault("orientation", "landscape" if face["type"] == "battlefield" else "portrait")
    return face


class Minter:
    """Adds printings for products the gallery does not list, and the cards that hold them."""

    def __init__(self, files: dict[str, dict]):
        self.files = files
        self.cards = {c["number"]: c for body in files.values() for c in body["cards"]}
        self.by_name: dict[tuple[str, str | None], dict] = {}
        self.by_legend_tag: dict[tuple[str, str], dict] = {}
        self.token_faces: dict[str, dict] = {k.casefold(): dict(v) for k, v in EXTRA_TOKEN_FACES.items()}
        for card in self.cards.values():
            self.by_name.setdefault((card["name"], card.get("subtitle")), card)
            if card.get("type") == "legend":
                for tag in card.get("tags", []):
                    self.by_legend_tag.setdefault((rbjson.fold(tag), rbjson.fold(card["name"])), card)
            if rbjson.card_layout(card) == "token" and "//" not in card["name"]:
                self.token_faces[card["name"].casefold()] = _token_face_from_card(card)

    def names_the_card(self, plan: Plan) -> bool:
        """False when the plan's card number already holds a card this product's name is not. "Jarvan IV, Exemplar of
        Demacia" is not RAD-179, Aphelios, Exalted. A signature is listed under its champion or its subtitle, so either
        part of the product's name may be the card's name."""
        card = self.cards.get(plan.card_number)
        if card is None:
            return True
        parts = {_folded(p) for p in plan.name.split(", ")} | {_folded(plan.name)}
        known = {_folded(card["name"]), _folded(card.get("subtitle") or ""),
                 _folded(f"{card['name']}, {card.get('subtitle') or ''}")} - {""}
        known |= {_folded(t) for t in card.get("tags", [])}
        return bool(parts & known)

    def _build_token_faces(self, name: str) -> list[dict]:
        faces: list[dict] = []
        for raw in name.split("//"):
            part = raw.strip()
            known = self.token_faces.get(part.casefold())
            if known is not None:
                faces.append(dict(known))
            else:
                faces.append({
                    "name": part,
                    "type": "token",
                    "superTypes": ["token"],
                    "domains": ["colorless"],
                    "orientation": "portrait",
                })
        return faces

    def _card(self, plan: Plan) -> dict:
        found = self.cards.get(plan.card_number)
        if found is not None:
            return found
        name, subtitle = _split_name(plan.name)
        source = self.cards.get(plan.base_number) if plan.base_number else None
        source = source or self.by_name.get((name, subtitle))
        if source is None and subtitle:
            source = self.by_legend_tag.get((rbjson.fold(name), rbjson.fold(subtitle)))
        facts = {k: v for k, v in (source or {}).items()
                 if k not in ("number", "uuid", "oracleId", "printings", "names", "subtitles", "texts", "effects")}
        if not source:
            facts = {"name": name, **({"subtitle": subtitle} if subtitle else {})}
            core = plan.card_number.split("-", 1)[1]
            if "//" in name:
                faces = self._build_token_faces(name)
                facts["type"] = "token"
                facts["superTypes"] = ["token"]
                facts["domains"] = ["colorless"]
                facts["orientation"] = "landscape" if all(f.get("orientation") == "landscape" for f in faces) else "portrait"
                facts["layout"] = "double_faced_token"
                facts["faces"] = faces
            elif _TOKEN_CORE.match(core):
                facts["type"] = "token"
                facts["superTypes"] = ["token"]
                facts["domains"] = ["colorless"]
                facts["orientation"] = "portrait"
                facts["layout"] = "token"
        facts.setdefault("layout", rbjson.card_layout({"number": plan.card_number, **facts}))
        card = {"number": plan.card_number, **facts, "printings": []}
        self.cards[plan.card_number] = card
        self.files.setdefault(plan.set_code, {"cards": []})["cards"].append(card)
        return card

    def _rarity(self, plan: Plan, product) -> str:
        rarity = (product.rarity or "").casefold()
        if rarity in RARITIES:
            return rarity
        core = plan.card_number.split("-", 1)[1]
        if _TOKEN_CORE.match(core) or "//" in plan.name:
            return "common"
        base = self.cards.get(plan.base_number) if plan.base_number else None
        return base["printings"][0]["rarity"] if base else FALLBACK_RARITY

    def mint(self, plan: Plan, product) -> dict:
        card = self._card(plan)
        printing: dict = {"id": plan.printing_id, "collectorNumber": plan.collector_number}
        if plan.suffix:
            printing["suffix"] = plan.suffix
        if plan.variant:
            printing["variant"] = plan.variant
        printing.update({"rarity": self._rarity(plan, product), "source": SOURCE, "identifiers": {}})
        card["printings"].append(printing)
        return printing

    def sort(self) -> None:
        for body in self.files.values():
            for card in body["cards"]:
                card["printings"].sort(key=lambda p: (p.get("source") == SOURCE, p["id"]))
            minted = [c for c in body["cards"] if all(p.get("source") == SOURCE for p in c["printings"])]
            gallery = [c for c in body["cards"] if c not in minted]
            body["cards"] = gallery + sorted(minted, key=lambda c: c["number"])


def product_finishes(recorded: dict[str, list[str]], rows) -> dict[int, set[str]]:
    """Each product's finishes: those an earlier run recorded, plus one for each of today's price rows."""
    finishes: dict[int, set[str]] = collections.defaultdict(set)
    for product_id, found in recorded.items():
        finishes[int(product_id)].update(found)
    for row in rows:
        finish = tcgcsv.FINISHES.get(row.get("subTypeName"))
        if finish and row.get("productId") is not None:
            finishes[int(row["productId"])].add(finish)
    return finishes


def finish_record_text(finishes: dict[int, set[str]]) -> str:
    lines = [f'  "{pid}": {json.dumps(sorted(found))}' for pid, found in sorted(finishes.items()) if found]
    return "{\n" + ",\n".join(lines) + "\n}\n"


def _with_image(printing: dict, url: str | None, *, status: str, uris: dict[str, str] | None) -> None:
    """Place image metadata right after rarity (preserving legacy image/imageSource order), in place."""
    rest = {k: v for k, v in printing.items() if k not in ("image", "imageSource", "imageStatus", "imageUris")}
    is_minted = rest.get("source") == SOURCE
    printing.clear()
    placed = False
    for k, v in rest.items():
        printing[k] = v
        if k == "rarity":
            if url is not None:
                printing["image"] = url
                if is_minted:
                    printing["imageSource"] = IMAGE_SOURCE
            printing["imageStatus"] = status
            if uris:
                printing["imageUris"] = uris
            placed = True
    if not placed:
        if url is not None:
            printing["image"] = url
            if is_minted:
                printing["imageSource"] = IMAGE_SOURCE
        printing["imageStatus"] = status
        if uris:
            printing["imageUris"] = uris


def add_images(printings, has_image) -> int:
    """Attach TCGplayer image URLs, ``imageStatus`` and ``imageUris`` across all English printings.

    Minted printings (no gallery image) take their first served TCGplayer product image with
    ``imageSource: "tcgplayer"``, ``imageStatus: "highres_scan"`` and ``imageUris: {"tcgplayer": ...}``, or
    ``imageStatus: "missing"`` when no TCGplayer image is served. Gallery printings keep their Riot ``image``
    and ``imageStatus: "official"``, adding ``imageUris.tcgplayer`` whenever TCGplayer also serves a scan.
    Returns how many minted printings gained an image.
    """
    added = 0
    for p in printings:
        pids = sorted(p.get("identifiers", {}).get("tcgplayerProductIds", []))
        tcg_pid = next((pid for pid in pids if has_image(pid)), None)
        tcg_url = IMAGE_URL.format(tcg_pid) if tcg_pid is not None else None
        if p.get("source") == SOURCE:
            if "image" in p and p.get("imageSource") != IMAGE_SOURCE:
                continue
            if tcg_url is not None:
                _with_image(p, tcg_url, status="highres_scan", uris={"tcgplayer": tcg_url})
                added += 1
            else:
                _with_image(p, None, status="missing", uris=None)
        elif "image" in p:
            uris = {"riot": p["image"]}
            if tcg_url is not None:
                uris["tcgplayer"] = tcg_url
            _with_image(p, p["image"], status="official", uris=uris)
        else:
            _with_image(p, None, status="missing", uris=None)
    return added


def image_check(record: set[int], probe: bool):
    """has_image(product id) for add_images: the record, and with probe a HEAD of each product it lacks, kept in the
    record when the image is served."""
    def has_image(pid: int) -> bool:
        if pid not in record and probe and net.head_status(IMAGE_URL.format(pid)) is None:
            record.add(pid)
        return pid in record
    return has_image


def apply(files: dict[str, dict], sets: list[dict], groups: list[dict], products_of, finishes: dict[int, set[str]],
          has_image=lambda pid: False) -> dict:
    """Write the product ids, finishes, images, treatments and group ids into ``files`` and ``sets`` in place; returns
    the review document and counts. ``products_of(group_id)`` lists a group's products; ``has_image(product id)`` says
    whether TCGplayer serves its image."""
    _remove_minted(files)
    # Clear finishes/finishesInferred across ALL printings (including non-EN) for clean idempotent reruns.
    for body in files.values():
        for c in body["cards"]:
            for p in c["printings"]:
                p.pop("finishes", None)
                p.pop("finishesInferred", None)
    # English printings only: TCGplayer sells no other language, and a ~ko id is not a key a product can name
    by_key = {p["id"]: p for body in files.values() for c in body["cards"] for p in c["printings"]
              if rbjson.language(p) == "en"}
    set_codes = {s["id"]: s for s in sets}
    for s in sets:
        if s.get("tcgplayerAbbreviation"):
            set_codes[s["tcgplayerAbbreviation"]] = s
    sizes = collections.Counter(s.get("collectorNumberMax") for s in sets if s.get("type") not in ("promo", "box"))
    # A size two sets share cannot place a promo, so it is left out and the promo goes to review.
    set_of_size = {s["collectorNumberMax"]: s["id"] for s in sets
                   if s.get("type") not in ("promo", "box") and "collectorNumberMax" in s and sizes[s["collectorNumberMax"]] == 1}
    set_of_name = {r["name"]: s["id"] for s in sets for r in s.get("releases", []) if r.get("language", "en") == "en"}
    minter = Minter(files)
    counts: collections.Counter = collections.Counter()
    review: dict = {"unmatched": [], "unmatched_groups": []}

    def unmatched(product, set_entry: dict) -> None:
        counts["unmatched"] += 1
        review["unmatched"].append({"productId": product.product_id, "group": set_entry["id"],
                                    "name": product.name, "number": product.number})

    for p in by_key.values():
        p.get("identifiers", {}).pop("tcgplayerProductIds", None)
        p.pop("tcgplayer", None)
    for s in sets:
        s.pop("tcgplayerGroupIds", None)
    for group in sorted(groups, key=lambda g: g["groupId"]):
        set_entry = set_codes.get(group.get("abbreviation") or "")
        if set_entry is None:
            products = products_of(group["groupId"])
            review["unmatched_groups"].append({
                "groupId": group["groupId"], "name": group["name"], "abbreviation": group.get("abbreviation"),
                "singles": sum(1 for p in products if p.is_single)})
            counts["unmatched_group_singles"] += sum(1 for p in products if p.is_single)
            continue
        set_entry.setdefault("tcgplayerGroupIds", []).append(group["groupId"])
        for product in sorted(products_of(group["groupId"]), key=lambda p: p.product_id):
            if not product.is_single:
                counts["sealed"] += 1
                continue
            plan = plan_product(product, set_entry, set_of_size, set_of_name)
            if plan is None:
                unmatched(product, set_entry)
                continue
            printing = by_key.get(plan.printing_id)
            match = MATCH
            if printing is None:
                if not minter.names_the_card(plan):
                    unmatched(product, set_entry)
                    continue
                printing = by_key[plan.printing_id] = minter.mint(plan, product)
                counts["minted"] += 1
            if printing.get("source") == SOURCE:
                match = MINTED
                held = printing.get("tcgplayer", {}).get("name")
                if held and _TAG.sub("", held).strip() != plan.name:
                    unmatched(product, set_entry)
                    continue
            ids = printing.setdefault("identifiers", {}).setdefault("tcgplayerProductIds", [])
            if product.product_id not in ids:
                ids.append(product.product_id)
            printing["tcgplayer"] = {"name": product.name, "match": match}
            found = finishes.get(product.product_id, set())
            if found:
                printing["finishes"] = sorted(set(printing.get("finishes", [])) | found)
            counts["matched"] += 1
    counts["finishes_inferred"] = _infer_stamp_finishes(by_key) + _infer_remaining_finishes(files, sets)
    counts["images_from_tcgplayer"] = add_images(by_key.values(), has_image)
    minter.sort()
    rbjson.stamp_treatments(files, sets)
    all_printings = [p for body in files.values() for c in body["cards"] for p in c["printings"]]
    counts["printings_with_product"] = sum(1 for p in by_key.values() if p.get("identifiers", {}).get("tcgplayerProductIds"))
    counts["printings_with_finishes"] = sum(1 for p in all_printings if p.get("finishes"))
    return {"review": review, "counts": dict(counts)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="fetch TCGCSV again instead of reading .cache/tcgcsv")
    ap.add_argument("--probe-images", action="store_true",
                    help="ask TCGplayer's CDN for the images data/tcgplayer_images.json lacks (--refresh does too)")
    args = ap.parse_args()
    sets, files = rbjson.load_sets(), rbjson.load_cards()
    groups = tcgcsv.groups(CACHE, args.refresh)
    recorded = json.loads(FINISH_RECORD.read_text(encoding="utf-8")) if FINISH_RECORD.exists() else {}
    finishes = product_finishes(recorded, (row for g in groups for row in tcgcsv.prices(g["groupId"], CACHE, args.refresh)))
    images = set(json.loads(IMAGE_RECORD.read_text(encoding="utf-8"))) if IMAGE_RECORD.exists() else set()
    result = apply(files, sets, groups, lambda gid: tcgcsv.products(gid, CACHE, args.refresh), finishes,
                   image_check(images, args.refresh or args.probe_images))
    for stem, body in files.items():
        rbjson.dump(rbjson.CARDS / f"{stem}.json", body)
    rbjson.dump(rbjson.SETS, sets)
    FINISH_RECORD.write_text(finish_record_text(finishes), encoding="utf-8")
    IMAGE_RECORD.write_text("[\n" + ",\n".join(f"  {pid}" for pid in sorted(images)) + "\n]\n", encoding="utf-8")
    rbjson.dump(REVIEW, result["review"])
    print(" ".join(f"{k}={v}" for k, v in sorted(result["counts"].items())))


if __name__ == "__main__":
    main()
