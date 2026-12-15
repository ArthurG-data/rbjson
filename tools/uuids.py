"""A UUID for every card, printing, sealed product and oracle: given once, kept for good, the same however often it
is run.

    uv run python tools/uuids.py

A UUID belongs to what a record is, which is not always its id. A gallery printing is its printed code (OGN-119a)
and a card its number (OGN-119), but a printing rbjson minted from TCGplayer and a sealed product are a TCGplayer
product: their ids (OPP-OGN269.metal-best-of, origins-booster-display) are built from product names, which TCGplayer
may change, and a sealed id can pass to another product when the one holding it is delisted. So each record has one
identity key, and data/uuids.json maps each identity key ever seen to its UUID, per kind:

- ``id:<printed code>`` for a gallery printing, ``tcgplayer:<lowest product id>`` for a minted printing or a sealed
  product, ``id:<number>`` for a card, ``name:<folded name>|<folded subtitle>`` for an oracle (every reprint of one
  card, which shares its oracleId).
- An identity key seen for the first time gets ``uuid5(NAMESPACE, "<kind>:<id>")``, so a rebuild from nothing gives
  the same UUIDs. If the record replaces one that left, it takes that record's UUID instead: a record's alias keys
  (its id, its TCGplayer products, for a card the UUIDs of its printings) name what each was last on, in
  ``bridges``. A rune TCGplayer sold before the gallery listed it keeps its UUID when the gallery starts listing it,
  and a card renumbered with its printings keeps its UUID. An oracle's aliases are its cards' UUIDs, so a card Riot
  renames (a typo fixed in its name or subtitle) keeps its oracleId, and so do its reprints.
- A known identity key keeps its UUID. A record that leaves keeps its key, so it gets its UUID back if it returns.
- An oracle's first UUID is ``uuid5(NAMESPACE, "oracle:<name>|<subtitle>")`` (rbjson.oracle_id), which is
  what each oracleId was before the registry held them.
- A set's identity key is ``id:<code>``, and its aliases are its TCGplayer groups (``tcgplayerGroup:<id>``): a set
  recoded with its groups keeps its UUID. A set's first UUID is ``uuid5(NAMESPACE, "sets:<code>")``.
- A new TCGplayer product with the id of one that left (a sealed product relisted under its old name) is taken to be
  that product and gets its UUID; a product whose own key is known keeps its own, whatever id it now has.

``keys`` only grows and never changes a value: that is the whole promise, and ``history_errors`` checks it between
two versions of the registry (validate.py --since, run in CI).

``successors`` says what replaced a UUID that no record holds any more, per kind: {retired UUID: [UUIDs]}. A record
that answers to a key an earlier UUID was on, and is not that UUID, is the earlier one's successor, unless a live
record still holds the earlier one. This covers an oracle that joins another (a typo fixed in a card's name), a card
that takes the printings of another, and a minted printing whose TCGplayer product now sits on a gallery printing.
A UUID held by a live record has no successors: a record that returns is live again. A sealed product or a minted
printing's ``id:`` alias is left out, because a name passing to another product does not make that product the first
one's replacement. ``--successors-since REF`` runs the same rule against the registry as git REF had it, once, for
UUIDs that left before successors were recorded.
"""
from __future__ import annotations

import argparse
import collections
import json
import subprocess
import uuid
from pathlib import Path

import illustrations
import rbjson

NAMESPACE = rbjson.NAMESPACE
REGISTRY = rbjson.ROOT / "data" / "uuids.json"
KINDS = ("cards", "printings", "products", "oracles", "sets", "illustrations")
PARTS = ("keys", "bridges", "successors")
# The prefix of a first UUID's name, where it is not the kind: an oracleId was uuid5("oracle:...") before the registry
# held oracles, and stays so.
PREFIX = {"oracles": "oracle", "illustrations": "illustration"}


class Conflict(Exception):
    """Two live records whose identity keys hold one UUID: a record that came back while the one that took its UUID
    is still here. A person decides which is which."""


def empty() -> dict:
    return {k: {part: {} for part in PARTS} for k in KINDS}


def parse(text: str) -> dict:
    """A registry from its JSON, with every kind and part: one written before a kind or successors existed holds none
    of it."""
    registry = json.loads(text)
    for kind in KINDS:
        for part in PARTS:
            registry.setdefault(kind, {}).setdefault(part, {})
    return registry


def load(path: Path = REGISTRY) -> dict:
    return parse(path.read_text(encoding="utf-8")) if path.exists() else empty()


def save(registry: dict, path: Path = REGISTRY) -> None:
    """Keys sorted, and each UUID's successors, so a run that changes nothing leaves the file as it was."""
    body = {k: {**{part: dict(sorted(registry[k][part].items())) for part in ("keys", "bridges")},
                "successors": {u: sorted(v) for u, v in sorted(registry[k]["successors"].items())}} for k in KINDS}
    rbjson.dump(path, body)


def first(kind: str, key: str, used: set[str]) -> str:
    """The UUID of a record first seen: uuid5 of its kind and id, or of ``<kind>:<id>#2`` and on in the rare case that
    UUID is taken."""
    n = 1
    while True:
        u = str(uuid.uuid5(NAMESPACE, f"{PREFIX.get(kind, kind)}:{key}" + (f"#{n}" if n > 1 else "")))
        if u not in used:
            return u
        n += 1


def _products(record: dict) -> list[int]:
    return sorted(record.get("identifiers", {}).get("tcgplayerProductIds", []))


def identity(kind: str, record: dict) -> str:
    """The key a record's UUID belongs to: what the record is, which outlives its id."""
    if kind == "cards":
        return f"id:{record['number']}"
    if kind == "oracles":
        return f"name:{record['id']}"
    if kind in ("sets", "illustrations"):
        return f"id:{record['id']}"
    products = _products(record)
    if products and (kind == "products" or record.get("source") == "tcgplayer"):
        return f"tcgplayer:{products[0]}"
    return f"id:{record['id']}"


def _aliases(kind: str, record: dict) -> list[str]:
    """Every key the record answers to: its identity, its id, its TCGplayer products, a card's printings, an oracle's
    cards, an illustration's printings, a set's TCGplayer groups."""
    if kind == "oracles":
        return [identity(kind, record), *sorted(f"card:{c['uuid']}" for c in record["cards"])]
    if kind == "cards":
        return [f"id:{record['number']}", *sorted(f"printing:{p['uuid']}" for p in record["printings"])]
    if kind == "illustrations":
        return [f"id:{record['id']}", *sorted(f"printing:{p['uuid']}" for p in record["printings"] if "uuid" in p)]
    if kind == "sets":
        return [f"id:{record['id']}", *(f"tcgplayerGroup:{g}" for g in sorted(record.get("tcgplayerGroupIds", [])))]
    return list(dict.fromkeys([identity(kind, record), f"id:{record['id']}",
                               *(f"tcgplayer:{pid}" for pid in _products(record))]))


def successors(prior: dict, kind: str, records: dict[str, dict], out: dict[str, str]) -> dict[str, set[str]]:
    """{UUID: the UUIDs of ``records`` that replaced it}: each live record that answers, by an alias other than its
    identity, to a UUID ``prior`` (an earlier view of the registry, or its state before this run) had on that alias,
    which is not the record's own and which no live record holds. ``out`` is {record id: its UUID}."""
    part, held, found = prior[kind], set(out.values()), collections.defaultdict(set)
    for rid, record in records.items():
        key = identity(kind, record)
        for alias in _aliases(kind, record):
            # an id is a name, and a name passing to another product does not make it the first one's replacement
            if alias == key or (alias.startswith("id:") and not key.startswith("id:")):
                continue
            # a key and a bridge can name two UUIDs: the one an identity was first given, and the last record on it
            for old in {part["keys"].get(alias), part["bridges"].get(alias)} - {None, out[rid]}:
                if old not in held:
                    found[old].add(out[rid])
    return found


def _record_successors(registry: dict, kind: str, found: dict[str, set[str]], held: set[str]) -> None:
    """Merge ``found`` into the registry's successors, as a union, and drop the entry of any UUID that is live."""
    recorded = registry[kind].setdefault("successors", {})
    for old, new in found.items():
        recorded[old] = sorted(set(recorded.get(old, [])) | new)
    for u in held:
        recorded.pop(u, None)


def _assign(registry: dict, kind: str, records: dict[str, dict]) -> dict[str, str]:
    """{record id: UUID} for the live ``records`` of ``kind``; records new identity keys and the bridges in
    ``registry``. Nothing is written into the registry unless every record gets a UUID."""
    keys, bridges = registry[kind]["keys"], registry[kind]["bridges"]
    ident = {rid: identity(kind, r) for rid, r in records.items()}
    out: dict[str, str] = {}
    held: dict[str, str] = {}  # UUID -> the live record id holding it
    for rid in sorted(records, key=lambda r: ident[r]):
        u = keys.get(ident[rid])
        if u is None:
            continue
        if u in held:
            raise Conflict(f"{kind[:-1]} {rid} ({ident[rid]}) and {held[u]} both hold {u}: one of them came back "
                           f"after the other took its UUID")
        out[rid], held[u] = u, rid
    used = set(keys.values()) | set(bridges.values())
    for rid in sorted((r for r in records if r not in out), key=lambda r: ident[r]):
        # a record that left, named by one of this record's keys: the first alias that names a free UUID
        u = next((h for a in _aliases(kind, records[rid]) if (h := keys.get(a) or bridges.get(a)) and h not in held), None)
        u = u or first(kind, rid, used)
        out[rid], held[u] = u, rid
        used.add(u)
    _record_successors(registry, kind, successors(registry, kind, records, out), set(out.values()))
    for rid, record in records.items():
        keys.setdefault(ident[rid], out[rid])
        for alias in _aliases(kind, record):
            if alias != ident[rid]:
                bridges[alias] = out[rid]
    return out


def _stamp(record: dict, after: str, u: str, field: str = "uuid") -> None:
    """Put ``field`` right after the record's ``after`` field, in place."""
    rest = {k: v for k, v in record.items() if k != field}
    record.clear()
    for k, v in rest.items():
        record[k] = v
        if k == after:
            record[field] = u


def _run(registry: dict, kind: str, records: dict[str, dict], after: str) -> None:
    out = _assign(registry, kind, records)
    for rid, record in records.items():
        _stamp(record, after, out[rid])


def _oracles(files: dict[str, dict]) -> dict[str, dict]:
    """{oracle key: {"id": key, "cards": [...]}}: the cards of one name and subtitle, a card and its reprints."""
    out: dict[str, dict] = {}
    for b in files.values():
        for c in b["cards"]:
            key = rbjson.oracle_key(c)
            out.setdefault(key, {"id": key, "cards": []})["cards"].append(c)
    return out


def _illustrations(files: dict[str, dict], mapping: dict | None = None) -> dict[str, dict]:
    """{canon printing id: {"id": canon, "printings": [...]}}: printings sharing one illustration."""
    return illustrations.clusters(files, mapping)


def assign_cards(files: dict[str, dict], registry: dict, *, illustration_mapping: dict | None = None) -> None:
    """Stamp a UUID on every card and printing of ``files``, an illustrationId on every printing, and an oracleId on
    every card, and record them in ``registry``. Printings go first, then illustrations and cards, then oracles: each
    one's alias keys are the UUIDs of the one before."""
    _run(registry, "printings", {p["id"]: p for b in files.values() for c in b["cards"] for p in c["printings"]}, "id")
    illust = _illustrations(files, illustration_mapping)
    out_illust = _assign(registry, "illustrations", illust)
    for key, cluster in illust.items():
        for printing in cluster["printings"]:
            _stamp(printing, "uuid", out_illust[key], "illustrationId")
    _run(registry, "cards", {c["number"]: c for b in files.values() for c in b["cards"]}, "number")
    oracles = _oracles(files)
    out = _assign(registry, "oracles", oracles)
    for key, oracle in oracles.items():
        for card in oracle["cards"]:
            _stamp(card, "uuid", out[key], "oracleId")


def assign_sets(sets: list[dict], registry: dict) -> None:
    """Stamp a UUID on every set, right after its id, and record them in ``registry``."""
    _run(registry, "sets", {s["id"]: s for s in sets}, "id")


def assign_products(sealed: dict[str, dict], registry: dict) -> None:
    """Stamp a UUID on every sealed product, and record them in ``registry``."""
    _run(registry, "products", {p["id"]: p for b in sealed.values() for p in b["products"]}, "id")


def _live(files: dict[str, dict], sealed: dict[str, dict], sets: list[dict] | None = None,
          *, illustration_mapping: dict | None = None) -> dict[str, dict[str, dict]]:
    return {"sets": {s["id"]: s for s in sets or []},
            "cards": {c["number"]: c for b in files.values() for c in b["cards"]},
            "printings": {p["id"]: p for b in files.values() for c in b["cards"] for p in c["printings"]},
            "products": {p["id"]: p for b in sealed.values() for p in b["products"]},
            "oracles": _oracles(files),
            "illustrations": _illustrations(files, illustration_mapping)}


def _held(kind: str, record: dict) -> set[str]:
    """The UUIDs a live record holds: its own, for an oracle the oracleId its cards carry, or for an illustration the
    illustrationId its printings carry."""
    if kind == "oracles":
        return {c["oracleId"] for c in record["cards"] if "oracleId" in c}
    if kind == "illustrations":
        return {p["illustrationId"] for p in record["printings"] if "illustrationId" in p}
    return {record["uuid"]} if "uuid" in record else set()


def errors(files: dict[str, dict], sealed: dict[str, dict], registry: dict, sets: list[dict] | None = None,
           *, illustration_mapping: dict | None = None) -> list[str]:
    """The records whose UUID is missing or is not the one data/uuids.json gives their identity, and any UUID two
    records share. Sets are checked when ``sets`` is given."""
    found: list[str] = []
    every: collections.Counter = collections.Counter()
    oracles: collections.Counter = collections.Counter()
    illusts: collections.Counter = collections.Counter()
    for kind, records in _live(files, sealed, sets, illustration_mapping=illustration_mapping).items():
        keys = registry[kind]["keys"]
        for rid, record in sorted(records.items()):
            key = identity(kind, record)
            if kind == "oracles":
                for card in record["cards"]:
                    if "oracleId" not in card:
                        found.append(f"card {card['number']} has no oracleId: run the import chain, then tools/uuids.py")
                    elif card["oracleId"] != keys.get(key):
                        found.append(f"card {card['number']}: oracleId {card.get('oracleId')} is not the one "
                                     f"data/uuids.json gives {key}, {keys.get(key)}: run tools/uuids.py")
                oracles.update(_held(kind, record))
                continue
            if kind == "illustrations":
                for printing in record["printings"]:
                    if "illustrationId" not in printing:
                        found.append(f"printing {printing['id']} has no illustrationId: run the import chain, then tools/uuids.py")
                    elif printing["illustrationId"] != keys.get(key):
                        found.append(f"printing {printing['id']}: illustrationId {printing.get('illustrationId')} is not the one "
                                     f"data/uuids.json gives {key}, {keys.get(key)}: run tools/uuids.py")
                illusts.update(_held(kind, record))
                continue
            if "uuid" not in record:
                found.append(f"{kind[:-1]} {rid} has no uuid: run the import chain, then tools/uuids.py")
                continue
            if keys.get(key) != record["uuid"]:
                found.append(f"{kind[:-1]} {rid}: uuid {record['uuid']} is not the one data/uuids.json gives {key}, "
                             f"{keys.get(key)}: run tools/uuids.py")
            every[record["uuid"]] += 1
    found += [f"uuid {u} is on {n} records" for u, n in sorted(every.items()) if n > 1]
    found += [f"oracleId {u} is on the cards of {n} names" for u, n in sorted(oracles.items()) if n > 1]
    found += [f"illustrationId {u} is on the printings of {n} clusters" for u, n in sorted(illusts.items()) if n > 1]
    return found


def history_errors(before: dict, after: dict) -> list[str]:
    """What breaks the promise between two versions of the registry: an identity key dropped or given another UUID."""
    found = []
    for kind in KINDS:
        now = after[kind]["keys"]
        for key, u in sorted(before[kind]["keys"].items()):
            if key not in now:
                found.append(f"{kind[:-1]} {key}: its uuid {u} was dropped from data/uuids.json")
            elif now[key] != u:
                found.append(f"{kind[:-1]} {key}: its uuid changed from {u} to {now[key]}")
    return found


def registry_at(ref: str) -> dict:
    """data/uuids.json as git ``ref`` has it; empty at a commit from before the registry existed."""
    path = REGISTRY.relative_to(rbjson.ROOT).as_posix()

    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=rbjson.ROOT, capture_output=True, text=True)
    if git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode != 0:
        raise SystemExit(f"git knows no such commit: {ref}")
    if git("cat-file", "-e", f"{ref}:{path}").returncode != 0:
        return empty()
    return parse(git("show", f"{ref}:{path}").stdout)


def backfill_successors(registry: dict, prior: dict, sets: list[dict], files: dict[str, dict],
                        sealed: dict[str, dict]) -> None:
    """Record, in ``registry``, the successors the rule finds between ``prior``, an earlier registry, and the stamped
    live records: for UUIDs that left before successors were recorded. It adds to what is recorded, so a second run
    changes nothing."""
    for kind, records in _live(files, sealed, sets).items():
        out = {rid: next(iter(held)) for rid, r in records.items() if (held := _held(kind, r))}
        found = successors(prior, kind, {rid: records[rid] for rid in out}, out)
        _record_successors(registry, kind, found, set(out.values()))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--successors-since", metavar="REF",
                    help="also record the successors found against data/uuids.json as git REF had it")
    args = ap.parse_args()
    registry = load()
    sets, files, sealed = rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed()
    assign_sets(sets, registry)
    assign_cards(files, registry)
    assign_products(sealed, registry)
    if args.successors_since:
        backfill_successors(registry, registry_at(args.successors_since), sets, files, sealed)
    rbjson.dump(rbjson.SETS, sets)
    for stem, body in files.items():
        rbjson.dump(rbjson.CARDS / f"{stem}.json", body)
    for stem, body in sealed.items():
        rbjson.dump(rbjson.SEALED / f"{stem}.json", body)
    save(registry)
    live = _live(files, sealed, sets)
    retired = {k: len(set(registry[k]["keys"].values()) - set().union(*(_held(k, r) for r in live[k].values())))
               for k in KINDS}
    print("uuids: " + ", ".join(f"{len(live[k])} {k} ({retired[k]} retired, {len(registry[k]['successors'])} with "
                                f"successors)" for k in KINDS))


if __name__ == "__main__":
    main()
