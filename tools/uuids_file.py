"""Uuids.json, the UUID registry in the shape the four datasets share (contract version 1, docs/architecture/
DATASET_UUID_CONTRACT.md in AutoMana), built from the flattened records and data/uuids.json.

    {"meta": {"version", "date", "uuidsVersion": 1}, "data": {kind: {uuid: entry}}}

The kinds are printings, oracles, sets and products, and cards, which is rbjson's own: a card has a UUID, though the
contract does not need one. A live entry is ``{"id": <the record's key>}``, and a printing's also has its
``oracleId``. An oracle has no record, so its id is its key in data/uuids.json without the ``name:`` prefix.

``aliases`` are the ids a record had before, in the form of ``id``. Each id that data/uuids.json holds under the
kind's prefix (``name:`` for an oracle, ``id:`` for the rest) and that no live record has belongs to one UUID:
the one its bridge names, else the one its key names. A UUID no live record holds is retired, with the successors
data/uuids.json recorded for it (``successors``, see tools/uuids.py). It keeps an id when it has one, and for a
printing its oracleId when a card or oracle bridge still says it.

errors() is the build check: the document against dataset_uuids.schema.json, and every live record in it once, live,
under its kind, with its id (and a printing its oracleId).
"""
from __future__ import annotations

import collections
import functools
import json

from jsonschema import Draft202012Validator, FormatChecker

import illustrations
import rbjson
import release_schema

KINDS = ("printings", "oracles", "sets", "products", "cards", "illustrations")
MAX_ERRORS = release_schema.MAX_ERRORS
# {kind: its key in rbjson.flatten}
RECORDS = {"printings": "printings", "sets": "sets", "products": "products", "cards": "cards"}


def _prefix(kind: str) -> str:
    return "name:" if kind == "oracles" else "id:"


def live(flat: dict[str, dict]) -> dict[str, dict[str, dict]]:
    """{kind: {UUID: {"id": the record's key, ("oracleId": ...)}}} for the records of ``flat`` (rbjson.flatten)."""
    out: dict[str, dict[str, dict]] = {}
    for kind, key in RECORDS.items():
        out[kind] = {r["uuid"]: {"id": rid, **({"oracleId": r["oracleId"]} if kind == "printings" else {})}
                     for rid, r in flat[key].items() if "uuid" in r}
    out["oracles"] = {c["oracleId"]: {"id": rbjson.oracle_key(c)} for c in flat["cards"].values()}
    by_illust: dict[str, list[dict]] = collections.defaultdict(list)
    for p in flat["printings"].values():
        if "illustrationId" in p:
            by_illust[p["illustrationId"]].append(p)
    out["illustrations"] = {
        uid: {"id": min(members, key=illustrations._canon_key)["id"]}
        for uid, members in by_illust.items()
    }
    return out


def _oracle_of(registry: dict, card_oracles: dict[str, str], printing: str) -> str | None:
    """The oracle of a printing that is gone: its card's oracleId when the card is live, else the oracle the card
    was last on."""
    card = registry["cards"]["bridges"].get(f"printing:{printing}")
    if card is None:
        return None
    return card_oracles.get(card) or registry["oracles"]["bridges"].get(f"card:{card}")


def _kind(kind: str, now: dict[str, dict], registry: dict, card_oracles: dict[str, str]) -> dict[str, dict]:
    keys, bridges, recorded = registry[kind]["keys"], registry[kind]["bridges"], registry[kind]["successors"]
    prefix = _prefix(kind)
    live_ids = {e["id"] for e in now.values()}
    owner: dict[str, str] = {}
    for part in (keys, bridges):  # a bridge says where an id is now, so it comes second and wins
        for k, u in part.items():
            if k.startswith(prefix) and k[len(prefix):] not in live_ids:
                owner[k[len(prefix):]] = u
    ids: dict[str, list[str]] = collections.defaultdict(list)
    for x, u in sorted(owner.items()):
        ids[u].append(x)
    out: dict[str, dict] = {}
    for u in sorted(set(keys.values()) | set(bridges.values())):
        if u in now:
            entry = dict(now[u])
            if ids.get(u):
                entry["aliases"] = ids[u]
        else:
            entry = {"status": "retired", "successors": sorted(recorded.get(u, []))}
            if ids.get(u):
                # the id its identity key names when it has one, else the first: the others are its aliases
                last = next((x for x in ids[u] if keys.get(prefix + x) == u), ids[u][0])
                entry["id"] = last
                if rest := [x for x in ids[u] if x != last]:
                    entry["aliases"] = rest
            if kind == "printings" and (oracle := _oracle_of(registry, card_oracles, u)):
                entry["oracleId"] = oracle
        out[u] = entry
    return out


def document(flat: dict[str, dict], registry: dict, meta: dict) -> dict:
    """Uuids.json for the records of ``flat`` and the registry. ``meta`` is the release's version and date."""
    now = live(flat)
    card_oracles = {c["uuid"]: c["oracleId"] for c in flat["cards"].values() if "uuid" in c}
    return {"meta": {**meta, "uuidsVersion": 1},
            "data": {kind: _kind(kind, now[kind], registry, card_oracles) for kind in KINDS}}


@functools.cache
def _validators() -> tuple[Draft202012Validator, Draft202012Validator]:
    """The shared schema of the whole file, and its definition of a kind, for the custom kinds it leaves open."""
    schema = json.loads((release_schema.SHARED / "dataset_uuids.schema.json").read_text(encoding="utf-8"))
    kind = {"$ref": "dataset_uuids.schema.json#/$defs/kind"}
    reg = release_schema.registry()
    return (
        Draft202012Validator(schema, registry=reg, format_checker=FormatChecker()),
        Draft202012Validator(kind, registry=reg, format_checker=FormatChecker()),
    )


def _label(kind: str, entry: dict) -> str:
    return f"{kind[:-1] if kind != 'oracles' else 'oracle'} {entry['id']}"


def errors(doc: dict, flat: dict[str, dict]) -> list[str]:
    """What is wrong with ``doc``, the Uuids.json built from ``flat``: the document against dataset_uuids.schema.json
    and its custom kinds (cards, illustrations) against the schema's kind, each live record not in it once, live,
    under its kind, with its id (and a printing its oracleId), a UUID in two kinds, a successor that is not a UUID of
    the same kind, and an id two entries of a kind share. At most MAX_ERRORS of each sort."""
    schema, kind_schema = _validators()
    found = [f"Uuids.json: {e.json_path}: {e.message}" for e in schema.iter_errors(doc)]
    for custom in ("cards", "illustrations"):
        found += [f"Uuids.json: $.data.{custom}{e.json_path[1:]}: {e.message}"
                  for e in kind_schema.iter_errors(doc.get("data", {}).get(custom, {}))]
    data = doc.get("data", {})
    out = list(found[:MAX_ERRORS]) + ([f"Uuids.json: and {len(found) - MAX_ERRORS} more"] if len(found) > MAX_ERRORS else [])
    if found:
        return out  # the checks below assume the shape the schema describes
    expected = live(flat)
    checks: list[list[str]] = []
    for kind in KINDS:
        entries, mine = data[kind], []
        for u, want in sorted(expected[kind].items(), key=lambda kv: kv[1]["id"]):
            entry, label = entries.get(u), _label(kind, want)
            if entry is None:
                mine.append(f"{label}: its uuid {u} is not in Uuids.json under {kind}")
            elif entry.get("status") == "retired":
                mine.append(f"{label}: its uuid {u} is retired in Uuids.json")
            else:
                if entry["id"] != want["id"]:
                    mine.append(f"{label}: Uuids.json gives its uuid {u} the id {entry['id']}")
                if kind == "printings" and entry["oracleId"] != want["oracleId"]:
                    mine.append(f"{label}: Uuids.json gives its uuid {u} the oracleId {entry['oracleId']}, "
                                f"not {want['oracleId']}")
        mine += [f"Uuids.json {kind}: {_label(kind, e)} ({u}) is live but no record has it"
                 for u, e in sorted(entries.items()) if e.get("status") != "retired" and u not in expected[kind]]
        checks.append(mine)
    where: dict[str, list[str]] = collections.defaultdict(list)
    for kind, entries in data.items():
        for u in entries:
            where[u].append(kind)
    checks.append([f"Uuids.json: uuid {u} is in {' and '.join(sorted(k))}" for u, k in sorted(where.items()) if len(k) > 1])
    for kind in KINDS:
        entries = data[kind]
        checks.append([f"Uuids.json {kind}: {u} has the successor {s}, which is not a uuid of {kind}"
                       for u, e in sorted(entries.items()) for s in e.get("successors", []) if s not in entries])
        count = collections.Counter(x for e in entries.values() for x in ([e["id"]] if "id" in e else []) + e.get("aliases", []))
        checks.append([f"Uuids.json: id {x} is on {n} entries of {kind}" for x, n in sorted(count.items()) if n > 1])
    for mine in checks:
        out += mine[:MAX_ERRORS] + ([f"Uuids.json: and {len(mine) - MAX_ERRORS} more"] if len(mine) > MAX_ERRORS else [])
    return out
