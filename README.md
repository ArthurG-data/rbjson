# rbjson

An open dataset of [Riftbound](https://playriftbound.com) sets, cards, printings and sealed products, built from Riot's
official card gallery. Riftbound is Riot Games' League of Legends trading card game, launched in English on
31 October 2025 and in Korea on 18 September 2026. The gallery serves the whole catalogue as one JSON document, including sets ahead of their
street date, and rbjson turns that document into stable, versioned files a program can rely on.

Every gallery entry is one printing. The variants of one collector number (`OGN-119/298` and its alternate art
`OGN-119a/298`) are one card with two printings, and every printing keeps the gallery id and printed code it
came from, so a reader can always get back to Riot's own record.

<!-- counts:start -->
The data holds 15 sets, 1,514 cards, 3,851 printings and 85 sealed products. 1,823 printings are English, 652 are Korean and 1,376 are Simplified Chinese, each non-English printing beside its English twin on the same card, which carries its localized names and rules text. 3,436 printings come from the gallery and 415 from TCGplayer's catalogue: the runes, signatures, tokens and promos the gallery leaves out, 296 of them with TCGplayer's image. 1,814 English printings carry the TCGplayer product that sells them, and 1,776 carry the Cardmarket product that sells them. Every set, card, printing and sealed product has a UUID that never changes.
<!-- counts:end -->
The starter set names its parent, and each booster set carries its key art.

rbjson is the Riftbound sibling of [opjson](https://github.com/ArthurG-data/opjson) (One Piece),
[ygjson](https://github.com/ArthurG-data/ygjson) (Yu-Gi-Oh!) and [pkmjson](https://github.com/ArthurG-data/pkmjson)
(Pokémon sealed products). The four share one layout, one file shape and one release scheme, so a reader
written for one needs little change for another.

## Using the data

Each tagged release attaches the record files and the UUID registry to a GitHub release:

```
https://github.com/ArthurG-data/rbjson/releases/latest/download/AllSets.json
https://github.com/ArthurG-data/rbjson/releases/latest/download/AllOracles.json
https://github.com/ArthurG-data/rbjson/releases/latest/download/AllCards.json
https://github.com/ArthurG-data/rbjson/releases/latest/download/AllPrintings.json
https://github.com/ArthurG-data/rbjson/releases/latest/download/AllProducts.json
https://github.com/ArthurG-data/rbjson/releases/latest/download/Legality.json
https://github.com/ArthurG-data/rbjson/releases/latest/download/AllRules.json
https://github.com/ArthurG-data/rbjson/releases/latest/download/AllTranslations.json
https://github.com/ArthurG-data/rbjson/releases/latest/download/Changes.json
https://github.com/ArthurG-data/rbjson/releases/latest/download/Uuids.json
https://github.com/ArthurG-data/rbjson/releases/latest/download/AllUuids.json
https://github.com/ArthurG-data/rbjson/releases/latest/download/rbjson.sqlite.gz
```

Every file is `{"meta": {"version": "0.8.0", "date": "2026-12-15", "contractVersion": 2, "sources": {...}}, "data": {...}}`, with no
other top-level key. `meta.version` is the release version without its `v`. `meta.date` is the day, in UTC, of the
last commit that changed `sets/`, `data/`, `legality/`, `mappings/` or `sources.json`, so a release that changes only code keeps the date before it and
building the same commit twice gives the same bytes. `meta.sources` summarizes every upstream snapshot from `sources.json`
(`url`, `fetchedAt`, `counts`). `meta.contractVersion` is `2` in the four record files: they
follow version 2 of the contract the four datasets share (opjson, pkmjson, ygjson and rbjson). `Uuids.json` has
`uuidsVersion` in its place; `AllOracles.json`, `Legality.json`, `AllRules.json`, `AllTranslations.json` and `Changes.json` carry `version`, `date` and `sources`; and legacy `AllUuids.json` keeps `{version, date}` unchanged. All the files come
from one build, so a reader that downloads them separately can check that the versions agree. In the four record
files every record has an `id` equal to its key; in `AllOracles.json` every record has an `oracleId` equal to its key.

| File | Keyed by | Holds |
|---|---|---|
| `AllSets.json` | set code (`OGN`) | the set's `id` and `uuid`, type, set size, parent set, TCGplayer group ids (`tcgplayerGroupIds`), Cardmarket expansion ids (`cardmarketExpansionIds`), `cardCount`, `printingCount`, `languages`, and per release (`en`, `ko`, `zh-cn`) the name, date, source page and key art |
| `AllOracles.json` | `oracleId` (UUID) | Scryfall `oracle_cards` equivalent: one canonical gameplay record per `oracleId` with canonical facts (`name`, `subtitle`, `type`, `superTypes`, `domains`, `energy`, `power`, `might`, `mightBonus`, `tags`, `text`, `effect`, `keywords`, `orientation`, `layout`, `faces`), `isTournamentLegal`, Scryfall-style `legalities`, `firstReleasedAt`, `cardIds`, and `printingIds` |
| `AllCards.json` | card number (`OGN-119`) | the card number again as `id`, the card's `uuid` and `oracleId`, the facts every printing of the card shares (including official `text`, Equipment `effect`, `keywords`, `orientation`, `layout`, double-faced token `faces`, localized `names`/`subtitles`/`texts`/`effects`, `isTournamentLegal`, and `legalities`), its set, and the ids of its printings |
| `AllPrintings.json` | printing id (`OGN-119a`, `OGN-119a~ko`, `OGN-119a~zh-cn`) | the printing's `id`, `uuid`, `oracleId`, and `illustrationId`, set, card number, language, collector number, suffix, rarity, image link (`image`, `imageStatus`, `imageUris`), artists, finishes, treatment flags (`isOvernumbered`, `isAlternateArt`, `isSigned`, `isFullArt`, `isOversized`, `promoTypes`), `isTournamentLegal`, `legalities`, gallery, TCGplayer and Cardmarket (`cardmarketProductIds`, `cardmarketMetacardId`) identifiers |
| `AllProducts.json` | product id (`origins-booster-display`) | the sealed products: `id`, `uuid`, set, category, name, release date, TCGplayer and Cardmarket product ids, `contentsStatus`, and structured `contents` (decklists, nested products, pack pools, and non-card accessories under `other`) |
| `Legality.json` | `asOf`, `formats`, `rotationSchedule`, `events` | formal definitions for all 5 official formats (`standard`, `two_v_two`, `korea_standard`, `limited`, `ffa`), active `legalSetIds` and `bannedOracleIds` as of `meta.date`, 2028 Standard rotation schedule, and the full chronological banlist history |
| `AllRules.json` | `rules`, `errata`, `rulings` | Riot's official Core Rules / Tournament Rules / Patch Notes document index, core rules constants, `:rb_*:` inline symbol legend, canonical keywords, structured before/after card errata, and official Rules FAQ & Clarifications rulings mapped to `card` and `oracleId` |
| `AllTranslations.json` | `languages`, `vocabularies`, `sets`, `oracles` | localized closed-vocabulary labels (`type`, `superTypes`, `domains`, `rarity`, `keywords`, `tags`, etc.), localized set names, and per-`oracleId` localized `names`, `subtitles`, `texts`, `effects` and `tags` across all printed languages (`en`, `ko`, `zh-cn`) |
| `Changes.json` | `baseline`, `summary`, entity diffs | machine-readable diff against the prior release tag (`sets`, `oracles`, `cards`, `printings`, `products`, `banEvents`) |
| `Uuids.json` | kind, then UUID | every UUID rbjson has given, live or retired, with the id of its record, the ids it had before and what replaced it (see [UUIDs](#uuids)) |
| `AllUuids.json` | kind, then `keys` and `bridges` | the registry as rbjson published it before `Uuids.json`: every identity key and the other keys that lead to a UUID. It stays as it is until the readers that use it have moved |
| `rbjson.sqlite.gz` | SQLite 3 database | deterministic, fully indexed SQLite bundle containing normalized tables (`sets`, `set_releases`, `oracles`, `cards`, `card_names`, `card_texts`, `formats`, `card_legalities`, `printings`, `printing_identifiers`, `products`, `product_contents`, `ban_events`, `errata`, `rulings`, `ruling_oracles`, `uuids`, `meta`), verified with `PRAGMA integrity_check` and `PRAGMA foreign_key_check` |

The release also attaches:

| File | Holds |
|---|---|
| `AllSets.schema.json`, `AllCards.schema.json`, `AllPrintings.schema.json`, `AllProducts.schema.json` | the JSON Schema the build checked each record file against. Every field is declared |
| `AllOracles.schema.json`, `Legality.schema.json`, `AllRules.schema.json`, `AllTranslations.schema.json`, `Changes.schema.json` | the JSON Schemas of the companion release files |
| `AllUuids.schema.json` | the schema of `AllUuids.json` |
| `dataset_release.schema.json`, `dataset_uuids.schema.json` | unchanged copies of the two schemas opjson, rbjson, ygjson and pkmjson share (`schema/release/`). The four record schemas extend `dataset_release.schema.json`, and `Uuids.json` is checked against `dataset_uuids.schema.json` |
| `CHANGES.md` | human-readable release diff summary rendered from `Changes.json` |
| `<file>.gz`, for each JSON file | a gzip copy, with no time or file name in its header |
| `SHA256SUMS` | the SHA-256 of every other file (including `rbjson.sqlite.gz` and `CHANGES.md`): `sha256sum -c SHA256SUMS` checks a download |

The record schemas have no `$id` and refer to `dataset_release.schema.json` by its file name. To check a download in
Python, register the two shared copies under their file names:

```python
import json
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

def load(name):
    with open(name, encoding="utf-8") as f:
        return json.load(f)

registry = Registry().with_resources((name, Resource.from_contents(load(name)))
                                     for name in ("dataset_release.schema.json", "dataset_uuids.schema.json"))
Draft202012Validator(load("AllPrintings.schema.json"), registry=registry).validate(load("AllPrintings.json"))
Draft202012Validator(load("dataset_uuids.schema.json"), registry=registry).validate(load("Uuids.json"))
```

The files, the wrapper and the record ids follow version 2 of the contract; `Uuids.json` follows version 1 of the
registry format. The contract is `docs/architecture/DATASET_UUID_CONTRACT.md` in
[AutoMana](https://github.com/ArthurG-data/AutoMana).

The files are also what the repository's `data/` folder holds, flattened: a reader that wants the cards of one
set can read `data/cards/<set>.json` straight from a checkout instead.

## The sets

<!-- sets:start -->
| Code | Name | Type | Set size | Cards | Printings |
|---|---|---|---|---|---|
| OGN | Origins | booster | 298 | 311 | 1058 |
| OGS | Proving Grounds | starter | 24 | 28 | 76 |
| SFD | Spiritforged | booster | 221 | 261 | 855 |
| UNL | Unleashed | booster | 219 | 262 | 602 |
| VEN | Vendetta | booster | 166 | 215 | 490 |
| RAD | Radiance | booster | 167 | 201 | 465 |
| LGC | Legacy | booster |  | 0 | 0 |
| OPP | Riftbound Organized Play Promotional Cards | promo |  | 188 | 249 |
| PR | Riftbound Promotional Cards | promo |  | 16 | 16 |
| JDG | Riftbound Judge Promotional Cards | promo |  | 4 | 4 |
| RWB | Riftbound Worlds Bundle 2025 | box |  | 4 | 7 |
| SGN | Secret Garden | box | 3 | 3 | 3 |
| T12025 | T1 2025 Worlds Champion Bundles | box | 5 | 10 | 15 |
| GRFT | Gift of the Rift Bundle | box |  | 6 | 6 |
| RXKDA | Riftbound x K/DA: Couture Collection | box | 5 | 5 | 5 |
<!-- sets:end -->

Origins, Proving Grounds and Spiritforged count their Korean printings (`352`, `24` and `276`), and all six
gallery sets count their Simplified Chinese printings (`1,376` total). The three promo sets are TCGplayer's
promotional groups and have no set size of their own (see [TCGplayer products](#tcgplayer-products)).
A set holds more cards than its set size because overnumbered showcase cards, promos, runes and tokens sit
above or outside the numbered run. Vendetta and Radiance are in the gallery ahead of release, and a few of their
cards still lack a type or domain (see [Known gaps](#known-gaps)).

Proving Grounds ships with Origins, so `OGS` carries `parent: OGN`.

## Identity

Riot prints `{SET}-{NUMBER}{suffix}/{set size}` on every card. rbjson keeps the left half as the printing id
and drops the suffix for the card number:

| Printed | Card | Printing | Meaning |
|---|---|---|---|
| `OGN-119/298` | `OGN-119` | `OGN-119` | the base printing |
| `OGN-119a/298` | `OGN-119` | `OGN-119a` | an alternate art of the same card |
| `OGN-304*/298` | `OGN-304` | `OGN-304*` | a further variant of an overnumbered card (304 > 298) |
| `RAD-SP1/005` | `RAD-SP1` | `RAD-SP1` | a promo numbered in its own SP series |
| `RAD-R04a` | `RAD-R04` | `RAD-R04a` | a rune; runes are numbered R01 to R06 and carry no set size |
| `UNL-T01` | `UNL-T01` | `UNL-T01` | a token |

A card numbered above the set size is an overnumbered variant, and the gallery gives nearly all of them the
rarity `showcase`. The gallery's own entry id (`ogn-119a-298`) and printed code (`OGN-119a/298`) travel with
every printing under `identifiers`, so anything keyed on Riot's ids joins without a lookup table.

The same champion appears in several sets with different subtitles (Ahri, Inquisitive in Origins; Ahri,
Confident in Radiance). Each is its own card, because each has its own number, cost and stats. rbjson does
not yet link a reprint to the card it reprints.

### UUIDs

Every set, card, printing and sealed product also carries a `uuid`, the key a catalogue should store. A UUID belongs
to what a record is, which is not always its id. A gallery printing is its printed code, a card its number and a set
its code, but a
printing made from TCGplayer's catalogue and a sealed product are a TCGplayer product. Their ids
(`OPP-OGN269.metal-best-of`, `origins-booster-display`) are built from product names TCGplayer may change, and a
sealed id can pass to another product when the one holding it is delisted. So each record has an identity key:

| Record | Identity key |
|---|---|
| gallery printing | `id:<printing id>` |
| printing made from TCGplayer, sealed product | `tcgplayer:<lowest TCGplayer product id>` |
| card | `id:<number>` |
| set | `id:<code>` |
| oracle (a card and its reprints, see below) | `name:<name>\|<subtitle>`, both folded |
| illustration (distinct artwork cluster) | `id:<canonical printing id>` |

`data/uuids.json` maps every identity key ever seen to its UUID. None of the importers stamps UUIDs: running an
importer alone leaves its records without them, because a later importer may still attach the alias (such as a
TCGplayer product id) that bridges a record to an existing UUID. `tools/uuids.py` runs once, after the whole import
chain, and stamps every set, card, printing, oracle, illustration and sealed product:

- A key seen for the first time gets `uuid5(NAMESPACE, "<kind>:<id>")`, where `NAMESPACE` is
  `uuid5(NAMESPACE_URL, "https://github.com/ArthurG-data/rbjson")` and the kind is `cards`, `printings`, `products`
  or `sets` (`oracle` for an oracle, `illustration` for an artwork cluster). A rebuild from nothing gives every record the UUID it had.
- A known key keeps its UUID, however often the importers run and whatever id the record has now. Two promo
  printings whose names TCGplayer swaps keep their own UUIDs.
- A record with a new key that replaces one that left takes its UUID. The records' other ids, their TCGplayer
  products and, for a card, its printings' UUIDs say what each was on (`bridges`). So a rune TCGplayer sold
  before the gallery listed it keeps its UUID when the gallery starts listing it, a card renumbered with its
  printings keeps its UUID, a sealed product relisted under its old name gets its old UUID, and a set recoded
  with its TCGplayer groups keeps its UUID.
- A record that leaves keeps its key, so it gets its UUID back if it returns.
- A record that answers to a key an earlier UUID was on, and is not that UUID, is the earlier one's successor, and
  `data/uuids.json` records it under `successors` (`{retired UUID: [UUIDs]}`, per kind) when no live record holds the
  earlier UUID. Two oracles that join (a typo fixed in a card's name), a card that takes another card's printings
  and a minted printing whose TCGplayer product now sits on a gallery printing each leave one. A UUID that comes
  back to a live record loses its entry.

A key never changes UUID and is never dropped. `tools/validate.py --since <git ref>` checks that against an
earlier `data/uuids.json`, and CI runs it against the branch a PR targets and against where a branch was before
a push.

Every card also has an `oracleId`, as Scryfall's `oracle_id`: one UUID for every card with the same name and
subtitle, so a reader can group a card's reprints. Sett, The Boss at `OGN-269` and its Metal Best Of promo at
`OPP-OGN269` are two cards with two UUIDs and one `oracleId`. An oracle first seen gets
`uuid5(NAMESPACE, "oracle:<name>|<subtitle>")`, with both folded (casefolded, accents removed). After that
`data/uuids.json` holds it like any other UUID, with the oracle's cards' UUIDs as its bridges. So if Riot fixes a
typo in a card's name or subtitle, the card and its reprints keep their `oracleId`, and `validate.py --since`
refuses an `oracleId` that changed. `validate.py` refuses two cards of one `oracleId` that
state different types, domains, costs or might. Tags are not compared: a reprint can print other tags than its
first printing (Vayne, Hunter gains SENTINEL in Spiritforged).

Every printing also carries an `illustrationId` (Scryfall's `illustration_id` equivalent): printings that depict the
same illustration — across languages (`en`, `ko`, `zh-cn`), reprints, stamped promos, and unsigned/signed (`*`)
showcase pairs — share one UUIDv5. `tools/illustrations.py` computes clusters deterministically from
`mappings/illustrations.json` (built with perceptual hashing via `--scan`, with zero Pillow/network dependency in
offline builds and CI), and `tools/uuids.py` stamps each cluster's UUID using its member printings' UUIDs as bridges.

A printing carries its card's `oracleId` as well as its own `uuid` and `illustrationId`, so a reader that wants a
printing's oracle or artwork group does not have to join through another file. A card carries its number as `id`,
like every other record.

#### Resolving a UUID or an old id

`Uuids.json` lists the UUIDs of each kind (`printings`, `oracles`, `sets`, `products`, `illustrations`, and rbjson's own `cards`):

```json
{"meta": {"version": "0.7.0", "date": "2026-12-03", "uuidsVersion": 1},
 "data": {"printings": {"<uuid>": {"id": "UNL-R01c", "oracleId": "<uuid>", "aliases": ["OPP-R01c"]},
                        "<uuid>": {"status": "retired", "successors": [], "id": "..."}},
          "oracles": {"<uuid>": {"id": "ahri|inquisitive"}},
          "sets": {"<uuid>": {"id": "OGN"}},
          "products": {"<uuid>": {"id": "origins-booster-display"}}}}
```

A live entry has the `id` of its record in the matching file (an oracle has no record, so its `id` is its key in
`data/uuids.json` without the `name:`), and a printing its `oracleId`. To resolve a UUID, look it up in its kind. If
the entry has `"status": "retired"`, no record holds it any more: follow `successors` to the UUIDs that replaced it
(each is in the same kind, and may itself be retired), or stop at an empty list. A retired entry keeps its last `id`
and, for a printing, its `oracleId` when rbjson still knows them. To resolve an id you stored, search the `id` and
`aliases` of the kind: `aliases` lists the ids a record had before (`OPP-R01c` is now `UNL-R01c`), and no id is on
two entries of a kind. A UUID is in one kind only. A reader ignores a kind it does not know. `build.py` and
`validate.py` check that every live record is in `Uuids.json` once, live, with its `id`, so a record without an
entry stops a release.

## Cards and printings

```json
{
  "number": "OGN-119",
  "uuid": "4a85c80e-3437-575d-a455-976f560f79a7",
  "oracleId": "dd18aebe-b532-5dc4-b566-576f98e0fd3f",
  "name": "Ahri",
  "subtitle": "Inquisitive",
  "type": "unit",
  "superTypes": ["champion"],
  "domains": ["mind"],
  "energy": 3,
  "power": 1,
  "might": 3,
  "tags": ["Ahri", "Ionia"],
  "printings": [
    {"id": "OGN-119", "uuid": "0f7ae80d-3f11-5775-8b23-b6630bd75746", "collectorNumber": 119, "rarity": "epic", "source": "riot-gallery",
     "image": "https://cmsassets.rgpub.io/sanity/images/dsfx7636/game_data_live/cfa28e1a...-744x1039.png?accountingTag=RB",
     "artists": ["Six More Vodka"],
     "identifiers": {"galleryId": "ogn-119-298", "publicCode": "OGN-119/298"}},
    {"id": "OGN-119a", "uuid": "fcc209de-b4d7-58c1-897b-211f929cfbf0", "collectorNumber": 119, "suffix": "a", "rarity": "showcase", "source": "riot-gallery",
     "image": "https://cmsassets.rgpub.io/sanity/images/dsfx7636/game_data_live/7adc5aa8...-744x1039.png?accountingTag=RB",
     "artists": ["Kudos Productions"],
     "identifiers": {"galleryId": "ogn-119a-298", "publicCode": "OGN-119a/298"}}
  ]
}
```

A card holds the facts every printing shares. All but `number`, `name` and `printings` are optional, and a
field is absent rather than null when the gallery gives nothing.

| Field | Meaning |
|---|---|
| `number` | Set code and collector number, without any variant suffix |
| `uuid` | The card's UUID, which never changes (see [UUIDs](#uuids)) |
| `oracleId` | Shared by the card and its reprints, and never changes (see [UUIDs](#uuids)) |
| `name` | The card's English name as printed |
| `names` | The name in each language the card has printings in, keyed by language: `{"en": "Ahri", "ko": "아리"}`. Present on a card with a non-English printing |
| `subtitle` | The epithet under a champion's name (Ahri, *Inquisitive*). One champion has one card per subtitle |
| `subtitles` | The subtitle in each language, in the same shape as `names`, on a card that has a subtitle and a non-English printing |
| `type` | `unit`, `spell`, `gear`, `battlefield`, `legend` or `rune` |
| `superTypes` | Any of `champion`, `signature`, `token`, `basic` |
| `domains` | The card's domains: `fury`, `calm`, `mind`, `body`, `order`, `chaos`, or `colorless` |
| `energy` | The energy cost |
| `power` | The power cost, paid in rune power |
| `might` | A unit's might |
| `mightBonus` | The might bonus a gear or spell grants |
| `tags` | The tags printed on the card: regions (Ionia), champions (Ahri), tribes (Poro) |
| `text` | Official English rules text from Riot's gallery, with canonical `:rb_*:` inline symbols preserved |
| `texts` | Official rules text in each language the card has localized text for, in the same shape as `names` |
| `effect` | Official English attached-unit granted effect for Equipment cards (separate from `text`, which holds `[Equip]`) |
| `effects` | Official attached-unit granted effect in each language, in the same shape as `texts` |
| `keywords` | Sorted canonical Riftbound keywords extracted deterministically from English `text` and `effect` (`tools/keywords.py`) |
| `orientation` | Card layout orientation from Riot's gallery (`landscape` for Battlefields, `portrait` for all other cards) |

A printing holds what sets one physical card apart from another with the same number.

| Field | Meaning |
|---|---|
| `id` | The printed code before the slash: `OGN-119`, `OGN-119a`, `OGN-304*`. A printing in another language adds `~` and its language to the English twin's id: `OGN-119a~ko` |
| `uuid` | The printing's UUID, which never changes (see [UUIDs](#uuids)) |
| `language` | `en`, `fr`, `de`, `ja` or `ko`. Absent means `en`; only `en` and `ko` are used today. A `ko` printing has the same number, suffix and rarity as its English twin, its own image, artists and gallery entry, and no TCGplayer data |
| `collectorNumber` | The number as an integer, as the gallery sorts by it |
| `suffix` | `a` or `*`, the variant mark printed after the number. Absent on the base printing |
| `rarity` | `common`, `uncommon`, `rare`, `epic` or `showcase` |
| `image` | A link to the card image on Riot's content delivery network, or on TCGplayer's for a printing the gallery has no image for. Not a copy |
| `imageSource` | `tcgplayer` when `image` is TCGplayer's product image: credit TCGplayer when showing it. Absent when the image is Riot's |
| `artists` | The illustrators the gallery credits |
| `source` | `riot-gallery`, or `tcgplayer` for a printing the gallery leaves out and TCGplayer sells (see [TCGplayer products](#tcgplayer-products)) |
| `identifiers.galleryId` | The gallery entry's id (`ogn-119a-298`). A Korean printing has its English twin's id, because the Korean gallery numbers its entries the same way |
| `identifiers.publicCode` | The code as the gallery prints it (`OGN-119a/298`) |
| `identifiers.tcgplayerProductIds` | The TCGplayer products that sell the printing (see [TCGplayer products](#tcgplayer-products)) |
| `identifiers.cardmarketProductIds` | The Cardmarket product that sells the printing, on an English printing whose name fits one card and one product (see [Cardmarket products](#cardmarket-products)) |
| `finishes` | `nonfoil` and/or `foil`: the finishes TCGplayer has priced the product in. Absent means unknown, never none: TCGplayer has never priced the printing, or it is a Korean printing TCGplayer does not sell |
| `finishesInferred` | `true` when `finishes` were not priced but inferred from the printing's stamp: every priced printing of the stamp has that one finish (Metal Best Of promos are foil). Absent when TCGplayer priced them |
| `finishesKnown` | In `AllPrintings.json` only, on every printing: `true` when it has `finishes`, `false` when they are unknown. A catalogue can store it as is, as AutoMana's `finishes_known` |
| `tcgplayer` | How the product was tied to the printing: its `name` and the `match`: `number` for a gallery printing, `minted` for one made from the product |

Official rules text, errata and FAQ rulings are reproduced with attribution to Riot Games for reference and
rules-engine use; no flavour text or card art is copied into the data (see `NOTICE`).

## Where the data comes from

The card gallery at `playriftbound.com/<locale>/card-gallery` is a Next.js page whose data lives at
`/_next/data/<build id>/<locale>/card-gallery.json`. The build id changes with every deploy of the site, so
`tools/gallery.py` reads it from the page on each run and never stores it. The JSON holds the gallery's set
list and every card entry, with its type, domains, costs, stats, tags, rarity, artist and image.

`tools/import_gallery.py` turns that document into `data/cards/<set>.json`:

1. Each entry's printed code is parsed into set, number and suffix.
2. Entries that share a number become one card. The entry without a suffix is the base; the card's facts come
   from it, and the variants become further printings.
3. A variant whose entry disagrees with the base on a card fact is recorded in `review/gallery.json` and takes
   the base's facts. The gallery tags 21 alternate arts differently from their base card today, and nothing
   else differs.
   A fact the gallery gets wrong, checked by hand against the printed card, is corrected from
   `mappings/gallery_corrections.json` on every printing of the card. Each correction states what the gallery says and what
   the card prints: the gallery tags Karma, Channeler (`OGN-235`) `Vi`, and its card reads KARMA · IONIA. When the
   gallery comes to agree with the card, the importer says the correction can go. When the gallery says something
   else again, the importer stops so the card is checked again. Cards of one name and subtitle whose tags differ
   (in any order) are listed in `review/gallery-tags.json`, since the gallery often tags a showcase reprint without
   its region: all 26 such groups were checked against the printed cards on 2026-11-27, and 27 corrections came of
   it. The two left, Vayne, Hunter and Gangplank, Naval, are printed with different tags.
4. Each locale in `LOCALES` (`ko-kr` and `zh-cn`) is fetched and its entries are matched to the English ones by
   gallery id. An entry whose card image differs from the English entry's is a printing in that language: it joins
   the English card as `<English id>~ko` or `<English id>~zh-cn`, with the same collector number, suffix and rarity,
   the localized image, artists and identifiers, and no TCGplayer data. The card gains the entry's localized `names`,
   `subtitles`, `texts` and `effects`. Stray unlocalized CMS duplicates (whose image equals an English card's) are
   ignored; genuinely unknown localized entries or sets lacking a release in `sets/sets.json` are reported.
5. A set the gallery lists that `sets/sets.json` does not is reported and its cards are skipped, because the
   gallery does not say what kind of product a set is. Adding the set by hand, with its type, is the one
   manual step a new set needs.

Which locales are imported was re-measured on 2026-12-14. The gallery serves `fr-fr`, `de-de`, `es-es`, `it-it`,
`ja-jp`, `ko-kr` and `zh-cn` with the same 1,408 `en-us` entry ids (plus one stray unlocalized `OGN-189/000` draft
on the fallback locales). In `fr-fr`, `de-de`, `es-es`, `it-it` and `ja-jp` every card image equals English: the
page is translated, the cards are not, so they hold no localized printings yet (`tools/import_gallery.py --probe-locales`
monitors them). In `ko-kr`, 652 entries (`OGN`: 352, `OGS`: 24, `SFD`: 276) have Korean card art and text, with
Origins and Proving Grounds launched on 18 September 2026 and Spiritforged on 11 December 2026. In `zh-cn`, 1,376
entries across all six gallery sets (`OGN`: 347, `OGS`: 24, `SFD`: 270, `UNL`: 280, `VEN`: 236, `RAD`: 219) have
Simplified Chinese card art and text, starting from China's 1 August 2025 Origins launch.

### Set art

A release's `keyArt` is the hero image of the set's announcement on playriftbound.com. It is hotlinked from
Riot's CDN, with the article as `source` and the image's pixel size as `size`. Riot serves no standalone set
logos, so `logo` stays empty. `OGS` has no announcement of its own and has no key art. `tools/validate.py --online`
checks that each key art URL is still served.

### TCGplayer products

`tools/import_tcgcsv.py` reads TCGplayer's Riftbound catalogue as [TCGCSV](https://tcgcsv.com) mirrors it
(category 89). TCGplayer's groups are the sets, and a group's abbreviation is the set code, so a product joins its
printing by set code and the number TCGplayer prints (`119a/298` in the Origins group is `OGN-119a`), with no
image comparison. Each matched printing gets the product under `identifiers.tcgplayerProductIds`, the product's
name under `tcgplayer`, and its `finishes`; each set gets its `tcgplayerGroupIds`.

A printing's finishes are the price sub-types TCGplayer has ever priced its product in: `Normal` is `nonfoil`,
`Foil` is `foil`. TCGplayer drops a sub-type's price row while it has no price, so `data/tcgplayer_finishes.json`
records every finish seen per product across runs, and a finish stays once seen. Origins: Proving Grounds is
sold in Normal only; every other set in both.

A product whose number the gallery does not list is minted as a printing with `source: "tcgplayer"`: the runes and
signatures the gallery leaves out, double-sided tokens (`T01 // T02` is `UNL-T01+T02`), and the promotional groups
`OPP`, `PR` and `JDG`, which are sets of type `promo` with no set size. A promo's number repeats across sets and
stamps, so its id names both. Sett, The Boss (Metal) (Best Of), sold at `269/298` in `OPP`, is
`OPP-OGN269.metal-best-of` on the card `OPP-OGN269`. A rune that names its set, `Calm Rune (Vendetta)` at `R02b`, is
`VEN-R02b`. A minted card copies its type, domains and tags from the card it reprints, or from another card with its
name and subtitle, and a minted printing has no gallery id.

A minted printing has no gallery image, so it takes its TCGplayer product's image from TCGplayer's CDN
(`https://tcgplayer-cdn.tcgplayer.com/product/<id>_in_1000x1000.jpg`), with `imageSource: "tcgplayer"` to credit
it. The image belongs to TCGplayer; a reader showing it should credit TCGplayer. Every printing also carries a
Scryfall-style `imageStatus` (`"official"`, `"highres_scan"`, `"placeholder"`, or `"missing"`) and provider-keyed
`imageUris` (`{"riot"?: ..., "tcgplayer"?: ...}`): gallery printings carry `imageStatus: "official"` with their Riot
image plus `imageUris.tcgplayer` whenever TCGplayer serves a verified scan, while minted printings carry
`"highres_scan"` when TCGplayer serves one and `"missing"` when TCGplayer's CDN answers 403 (many products have no
image whatever TCGCSV's `imageCount` says). `data/tcgplayer_images.json` records every product whose image the CDN
was seen to serve; `--refresh` (or `--probe-images`) asks about the rest, and a run from the cache reads only the
record. [The counts](#rbjson) say how many minted printings have an image.

A stamped printing TCGplayer has never priced takes the finish every priced printing of that stamp has. TCGplayer has
priced none of the 37 Metal Best Of products, so `STAMP_FINISHES` states them as foil, as Face to Face Games lists them.
A double-sided token's two numbers are sorted: TCGplayer's `T07 // T04` is `UNL-T04+T07`.

Listed in `review/tcgplayer-89.json`: oversized cards, singles with no number, a promo whose size is no set's, a second
product with another name on a minted id (TCGplayer lists Jarvan IV and Aphelios both at `179*/167`), and the groups
that are not sets (the bundles, Legacy, Secret Garden).

### Cardmarket products

`tools/import_cardmarket.py` reads Cardmarket's public product lists for Riftbound (game 22),
`products_singles_22.json` and `products_nonsingles_22.json` under
`downloads.s3.cardmarket.com/productCatalog/productList`, cached in `.cache/cardmarket`. Each set lists its
Cardmarket expansions in `cardmarketExpansionIds`; promotional and sealed expansions are configured in
`mappings/cardmarket_overrides.json` alongside verified per-product overrides (`productToPrinting`,
`sealedProductToId`, and `ignoreProducts`).

- **Singles (`products_singles_22.json`)**: a product has an id, `idMetacard`, name, and expansion (no collector
  number). Candidate names cover `<name>, <subtitle>`, `<name>`, and for Legends `<champion>, <name>`. When a set
  lists multiple versions of the same card (`(V.1)`, `(V.2)`, `(V.3)`), Cardmarket consistently orders versions in
  ascending showcase tier (base -> alt-art `a` -> overnumbered -> signed `*`, verified against `price_guide_22.json`).
  Runes, Nexus Night `b`/`c` promos, promo expansions (`6322`, `6483`, `6567`, `6588`, `6921`, `6947`), and
  all 86 `OPP` Metal Legends (`metal-prize-wall` vs `metal-best-of`) are disambiguated deterministically via
  `mappings/cardmarket_overrides.json`. Every matched English printing receives `identifiers.cardmarketProductIds`
  and `identifiers.cardmarketMetacardId`. Non-English printings receive none.
- **Sealed (`products_nonsingles_22.json`)**: English sealed products in `data/sealed/<set>.json` are matched to
  Cardmarket non-singles by expansion, SKU type, and deck/character tokens (plus `sealedProductToId` overrides),
  recording `identifiers.cardmarketProductIds`.
- **CardTrader boundary**: CardTrader's catalog API (`https://api.cardtrader.com/api/v2/games`) requires an
  authenticated API token (HTTP `401 Unauthorized` unauthenticated), so `rbjson` does not scrape CardTrader
  blueprint IDs in public CI; downstream consumers with API credentials retain authenticated CardTrader matching.

`review/cardmarket-22.json` lists any remaining ambiguous groups, unmapped singles/sealed SKUs, and unclaimed
expansions.

### Sealed products

`tools/import_sealed.py` writes `data/sealed/<set>.json` from the products TCGplayer sells in category 89 that are
not singles (no card number and no rarity), filed under the set whose `tcgplayerGroupIds` hold the product's
group. The shape is opjson's: `{"products": [...]}`, each with `id`, `set`, `category`, `name`, `releaseDate`,
`identifiers.tcgplayerProductIds`, `contentsStatus`, `contents` and `sources`. The id is the name lowercased and
joined with hyphens (`origins-booster-display`), unique across the dataset. `releaseDate` is TCGplayer's own date
for the product, else its group's `publishedOn`.

The `category` comes from the name, by ordered rules where the first match wins:

| Name | Category |
|---|---|
| ends in `Case` | `case` |
| ends in `Booster Display` | `booster_box` (the 24-pack box) |
| `[Set of 3]` or `(Set of 3)` | `display` (the sleeved booster pack art bundle) |
| ends in `Display` | `display` (Champion Deck and Showdown Decks displays) |
| `Sleeved Booster Pack` | `sleeved_booster_pack` |
| `Champion Deck`, `Showdown Decks`, `Box Set` | `starter_deck` |
| `Pre-Rift Event Kit` | `tournament_kit` |
| `Nexus Night Promo Pack` | `promo_pack` |
| `Vault Bundle`, `Pre-Rift Kit` | `collection` |
| `Booster Pack` | `booster_pack` |
| anything else | `other` (Bulk Runes) |

`tools/import_sealed.py` writes the baseline structure from TCGCSV, and `tools/enrich_sealed.py` enriches it from
curated `data/sealed_contents/decks.json` and `data/sealed_contents/products.json` plus standard Riftbound packaging
counts (`14` cards/booster pack, `24` packs/booster display, `6` displays/case, `4` decks/deck display, `12` packs/sleeved
art bundle):

- all **15 released preconstructed decks** carry their full verified cardlists (`contents.cards` with exact counts and
  printing IDs), plus accessories under `contents.other`;
- all collector box sets, Vault Bundles, Pre-Rift kits, and Bulk Runes carry exact card, pack, and accessory contents;
- unreleased products (Legacy Champion Decks, Vault Bundle, Pre-Rift kits) and unenumerated mystery packs stay `partial`
  until Riot publishes their contents (`76/85` `complete`, `9` `partial`, `0` `unknown`).

The products of a group that is not a set are listed in `review/sealed.json` with their group and name.

Riot also publishes a licensed [Content API](https://developer.riotgames.com/apis#riftbound-content-v1). It is
in beta and English only, and rbjson does not use it yet. When it leaves beta it is the better source, and
the gallery import stays as the cross-check.

## Known gaps

- **Minted printings.** A printing the gallery omits comes from TCGplayer's product list, so it has no artist and
  no gallery id, its rarity is TCGplayer's or the reprinted card's, and its image is TCGplayer's (`imageStatus:
  "highres_scan"` when served, `"missing"` when TCGplayer's CDN answers 403).
- **Non-English TCGplayer/Cardmarket coverage.** Korean and Simplified Chinese printings have no TCGplayer or
  Cardmarket ids because those catalogs list English products. The Korean overnumbered Ahri that Riot's launch
  article announces is not in the gallery and is not in the data.
- **CardTrader.** CardTrader's API requires authentication (`401` unauthenticated), so CardTrader blueprint ids are
  outside `rbjson`'s public catalog scope.
- **Unreleased sealed products.** 9 sealed products remain `partial` (unreleased Legacy decks/kits and mystery promo
  packs whose exact pools Riot has not published yet).

## Layout

- `sets/sets.json` lists every set, with its UUID, type, set size, parent and releases (with their key art). Hand-kept, and `tools/uuids.py` writes the UUIDs.
- `sources.json` records machine-readable upstream snapshot provenance (`schema/sources.schema.json`), stamped into `meta.sources` on release files.
- `legality/{formats,events}.json` holds formal definitions for all 5 official Riftbound formats (`standard`, `two_v_two`, `korea_standard`, `limited`, `ffa`), the 2028 Standard rotation schedule, and the append-only chronological ban/unban event ledger keyed by `oracleId`.
- `mappings/` holds curated editorial decisions validated by `tools/decisions.py`: `gallery_corrections.json` (verified Riot Gallery CMS fixes checked against printed cards), `print_overrides.json` (TCGplayer stamp finish rules & misprinted TCGCSV product number overrides), `cardmarket_overrides.json` (promo/sealed/disambiguation overrides for Cardmarket game 22), `illustrations.json` (verified same-art links for `illustrationId` clustering), and `translations.json` (localized closed vocabularies).
- `data/cards/<set>.json` holds the cards of one set, each with every printing of it. Written by the importer.
- `review/gallery.json` lists the variants whose gallery entry disagrees with their base. Written by the importer.
- `review/gallery-tags.json` lists the cards of one name and subtitle whose tags differ. Written by the same importer.
- `review/tcgplayer-89.json` lists the TCGplayer singles no printing matched and the groups that were not matched.
- `review/cardmarket-22.json` lists the Cardmarket singles/sealed products left unmatched and the expansions no set claims. Written by `tools/import_cardmarket.py`.
- `data/sealed/<set>.json` holds the sealed products of a set. Written by `tools/import_sealed.py`, enriched by `tools/enrich_sealed.py` from `data/sealed_contents/{decks,products}.json`, and linked to Cardmarket by `tools/import_cardmarket.py`.
- `data/rules/{rules,errata,rulings}.json` holds Riot's official Core/Tournament Rules metadata, symbol legend, canonical keywords, card errata, and Rules FAQ & Clarifications rulings. Written by `tools/import_rules.py`.
- `data/translations.json` holds localized closed vocabularies, set names, and per-`oracleId` card text across all printed languages (`en`, `ko`, `zh-cn`). Written by `tools/build_translations.py` from `mappings/translations.json`, `sets/sets.json` and `data/cards/*.json`.
- `review/sealed.json` lists the sealed products of groups that are not a set. Written by the sealed importer.
- `data/tcgplayer_finishes.json` records every finish TCGplayer has priced each product in, across runs.
- `data/tcgplayer_images.json` records the TCGplayer products whose image TCGplayer's CDN serves.
- `data/uuids.json` maps the identity key of every set, card, printing, sealed product, oracle and illustration ever seen to its UUID,
  and records what replaced each UUID that left (see [UUIDs](#uuids)). Written only by `tools/uuids.py`, after the
  import chain; never edited by hand.
- `schema/{sets,cards,sealed,rules,errata,rulings,translations,legality,sources}.schema.json` define the file shapes.
- `schema/release/` holds unchanged copies of `dataset_release.schema.json` and `dataset_uuids.schema.json`, the two
  schemas the four datasets share. They come from AutoMana's `docs/architecture/`. `tools/release_schema.py` builds
  the schema of each release file on them.
- `tools/` holds the importers (gallery, TCGCSV, sealed, Cardmarket, rules), `enrich_sealed.py`, `illustrations.py`,
  `keywords.py`, `build_translations.py`, `legality.py`, `decisions.py` (curated override drift validator), `sources.py`
  (upstream provenance), `package.py` (deterministic indexed `rbjson.sqlite.gz`), `changelog.py` (`Changes.json` &
  `CHANGES.md`), `check_losses.py` (CI shrink/regression guard), `stats.py` (dataset quality dashboard), `validate.py`,
  and `build.py` (with `release_schema.py` and `uuids_file.py`).
- `tests/` checks the tools against fixtures and the committed data against the schemas, provenance, governance, and packaging invariants.

## Building

```
uv sync --group dev
uv run python tools/refresh.py [--refresh]     # importers in order, uuids.py, import_rules.py, build_translations.py, sources.py, readme.py, validate.py
uv run python tools/readme.py [--check]        # write the README's counts and set table from the data
uv run python tools/import_gallery.py          # rebuild data/cards from the gallery (en-us, ko-kr, zh-cn), cached in .cache/ (--refresh to fetch again)
uv run python tools/import_tcgcsv.py           # TCGplayer product ids, finishes and imageUris, cached in .cache/tcgcsv
uv run python tools/import_sealed.py           # sealed products, after import_tcgcsv
uv run python tools/enrich_sealed.py           # apply verified decklists, product contents, and packaging counts
uv run python tools/import_cardmarket.py       # Cardmarket singles, metacards and sealed product ids, cached in .cache/cardmarket
uv run python tools/illustrations.py           # summarize illustrationId clusters (add --scan --write with Pillow to refresh mappings/illustrations.json)
uv run python tools/uuids.py                   # stamp every set, card, printing, oracle, illustration and sealed product UUID once, after the import chain
uv run python tools/import_rules.py            # official rules, errata, and FAQ rulings into data/rules/, cached in .cache/rules
uv run python tools/build_translations.py      # localized vocabularies, set names, and per-oracleId text into data/translations.json
uv run python tools/sources.py [--check]       # update or verify sources.json upstream provenance
uv run python tools/decisions.py [--check]     # audit curated editorial overrides under mappings/ and data/sealed_contents/
uv run python tools/legality.py [--online]     # validate legality/{formats,events}.json and optionally verify live EN/KO Rules Hub ban lists
uv run python tools/stats.py [--json|--markdown] # dataset quality & coverage dashboard
uv run python tools/validate.py [--online [--images]] [--since main]
uv run python tools/check_losses.py --since main # fail if any entity or coverage count regresses
uv run python tools/changelog.py --since v0.7.0  # generate release diff (Changes.json / CHANGES.md)
uv run python tools/build.py --version 0.8.0   # dist/: JSON files, schemas, gzip copies, rbjson.sqlite.gz, Changes.json, CHANGES.md, SHA256SUMS
uv run ruff check tools tests
uv run mypy tools
uv run pytest -q
```

`validate.py` checks the schemas, cross-references, curated editorial decisions (`decisions.py`), and upstream provenance
(`sources.py`): every printing is filed under its own number, no id or gallery entry appears twice, every printing's
language has a release, a non-English printing has an English twin, `names` and `subtitles` only name languages the card
has printings in, a TCGplayer product sits on one printing or sealed product, a Cardmarket product sits on one English
printing or sealed product, a Cardmarket expansion on one set, and a sealed product's contents name products, sets and
printings that exist. `--online` fetches the gallery again (and each localized gallery) and reports any printing whose
entry is gone and any entry the data lacks, asks TCGCSV whether every TCGplayer product id still exists, asks Cardmarket
whether every Cardmarket product id is still in its singles or non-singles list, and checks live Riot Rules Hub ban lists.
`--images` also asks Riot whether every card image is still served, so CI runs it only for a release tag.

Every record must carry the UUID `data/uuids.json` gives its id. `--since <ref>` also checks that no id has changed
or lost its UUID since that git ref.

`validate.py` also builds the four record files, companion files (`AllOracles.json`, `Legality.json`, `AllRules.json`,
`AllTranslations.json`) and `Uuids.json` in memory and checks them as `build.py` would: every record's `id` is its key,
each file matches its release schema (`tools/release_schema.py`), and `Uuids.json` matches `dataset_uuids.schema.json`
and holds every live record once, with its `id`. So a pull request catches what a release would refuse.

`build.py` refuses to write `dist/` while the data is invalid, or a record file its release schema does not describe.
It dates the release from git, so it needs the whole history and refuses a shallow clone (`--date` sets the date
instead).

## Releasing

Tag `vX.Y.Z` on `main`. CI validates the data, builds `dist/` and attaches every file `dist/SHA256SUMS` lists, and
`SHA256SUMS` itself, to a GitHub release named after the tag: the four Contract v2 record files, `AllOracles.json`,
`Legality.json`, `AllRules.json`, `AllTranslations.json`, `Changes.json`, `CHANGES.md`, `rbjson.sqlite.gz`, `Uuids.json`,
`AllUuids.json` (the old registry), the schemas, the two shared schemas, and a gzip copy of each JSON/schema file.
Readers follow `releases/latest/download/<file>`, so a new tag is all a release takes. The release needs the whole git
history to date its files and generate `Changes.json` / `CHANGES.md` against the prior tag, which the CI checkout fetches.

You can also publish a release from the GitHub web or app: choose a new tag `vX.Y.Z` on `main` and publish it.
CI runs the same checks and attaches the files to that release, usually within ten minutes. If a check
fails, CI turns the release back into a draft, so readers keep getting the previous one.

## Adding a set or refreshing the data

`.github/workflows/refresh.yml` runs `tools/refresh.py --refresh`, checks the result
(validator with the UUID history against `main`, loss guard, ruff, mypy, pytest) and, when the sources hold anything new, opens a pull
request from the branch `data/refresh`, or updates the one already open. A person reads the `review/` diffs and
merges it. A run that fails is the notice that something needs a person: a new set to add to `sets/sets.json`, a
UUID conflict, a correction the gallery now contradicts. It needs Settings > Actions > General > "Allow GitHub Actions
to create and approve pull requests". By hand:

1. Run `uv run python tools/refresh.py --refresh`. It runs `import_gallery`, `import_tcgcsv`, `import_sealed`,
   `enrich_sealed` and `import_cardmarket` in that order, each fetching its source again, then `tools/uuids.py` once to
   stamp every UUID, then `import_rules.py`, `build_translations.py`, `sources.py`, `readme.py` and `validate.py`.
2. If the gallery names a new set, the run stops there: add the set to `sets/sets.json` with its code, type, set
   size and English name, and its `cardmarketExpansionIds`, then run step 1 again. `refresh.py` runs `tools/uuids.py`
   after the importers, which stamps the new set and every other record's UUID once.
3. If two records claim one UUID (a record came back after another took its UUID), `tools/uuids.py` stops with a
   conflict and writes nothing: decide which record it is.
4. If the gallery stops listing a set, `import_gallery` removes that set's gallery printings and says so. A set
   the gallery still lists but sends no entry for is kept as it is.
5. Read `review/gallery.json`, `review/gallery-tags.json`, `review/tcgplayer-89.json`, `review/cardmarket-22.json` and `review/sealed.json` for anything new.
6. Run `uv run python tools/validate.py --online`, `uv run python tools/check_losses.py --since main`, `uv run mypy tools`, and `uv run pytest -q`.
7. Commit `sets/`, `mappings/`, `sources.json`, `data/` (with `data/uuids.json`), `review/`, and `README.md` together, so a release never mixes two snapshots.

## Licence

The tools are MIT (`LICENSE`). The data is CC BY 4.0 (`LICENSE-DATA`). rbjson is not endorsed by Riot Games;
see `NOTICE`.
