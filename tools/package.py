"""Build a deterministic, fully indexed SQLite distribution bundle (rbjson.sqlite.gz).

    uv run python tools/package.py [--output dist/rbjson.sqlite.gz] [--version 0.8.0] [--date 2026-12-15]

Takes the validated release documents from build.outputs(...) and produces a normalized SQLite database
with foreign keys, indexes, PRAGMA integrity_check, PRAGMA foreign_key_check, and byte-for-byte
deterministic serialization compressed with gzip (mtime=0).
"""
from __future__ import annotations

import argparse
import datetime
import gzip
import json
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

import legality
import rbjson
import sources
import uuids

SCHEMA_SQL = """
CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE sets (
    id TEXT PRIMARY KEY,
    uuid TEXT NOT NULL UNIQUE,
    type TEXT NOT NULL,
    collector_number_max INTEGER,
    parent TEXT REFERENCES sets(id),
    card_data_status TEXT,
    card_count INTEGER NOT NULL,
    printing_count INTEGER NOT NULL,
    languages_json TEXT NOT NULL,
    tcgplayer_group_ids_json TEXT,
    cardmarket_expansion_ids_json TEXT,
    raw_json TEXT NOT NULL
);

CREATE TABLE set_releases (
    set_id TEXT NOT NULL REFERENCES sets(id),
    language TEXT NOT NULL,
    name TEXT NOT NULL,
    release_date TEXT,
    source_url TEXT,
    key_art_url TEXT,
    PRIMARY KEY (set_id, language)
);

CREATE TABLE oracles (
    oracle_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    subtitle TEXT,
    type TEXT,
    super_types_json TEXT,
    domains_json TEXT,
    energy INTEGER,
    power INTEGER,
    might INTEGER,
    might_bonus INTEGER,
    tags_json TEXT,
    text TEXT,
    effect TEXT,
    keywords_json TEXT,
    orientation TEXT,
    layout TEXT,
    is_tournament_legal INTEGER NOT NULL,
    first_released_at TEXT,
    raw_json TEXT NOT NULL
);

CREATE TABLE cards (
    id TEXT PRIMARY KEY,
    uuid TEXT NOT NULL UNIQUE,
    oracle_id TEXT NOT NULL REFERENCES oracles(oracle_id),
    set_id TEXT NOT NULL REFERENCES sets(id),
    number TEXT NOT NULL,
    name TEXT NOT NULL,
    subtitle TEXT,
    type TEXT,
    super_types_json TEXT,
    domains_json TEXT,
    energy INTEGER,
    power INTEGER,
    might INTEGER,
    might_bonus INTEGER,
    tags_json TEXT,
    text TEXT,
    effect TEXT,
    keywords_json TEXT,
    orientation TEXT,
    layout TEXT NOT NULL,
    is_tournament_legal INTEGER NOT NULL,
    raw_json TEXT NOT NULL
);

CREATE TABLE card_names (
    card_id TEXT NOT NULL REFERENCES cards(id),
    language TEXT NOT NULL,
    name TEXT NOT NULL,
    subtitle TEXT,
    PRIMARY KEY (card_id, language)
);

CREATE TABLE card_texts (
    card_id TEXT NOT NULL REFERENCES cards(id),
    language TEXT NOT NULL,
    text TEXT,
    effect TEXT,
    PRIMARY KEY (card_id, language)
);

CREATE TABLE formats (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    region TEXT,
    release_language TEXT,
    raw_json TEXT NOT NULL
);

CREATE TABLE card_legalities (
    oracle_id TEXT NOT NULL REFERENCES oracles(oracle_id),
    format_id TEXT NOT NULL REFERENCES formats(id),
    status TEXT NOT NULL,
    PRIMARY KEY (oracle_id, format_id)
);

CREATE TABLE printings (
    id TEXT PRIMARY KEY,
    uuid TEXT NOT NULL UNIQUE,
    card_id TEXT NOT NULL REFERENCES cards(id),
    oracle_id TEXT NOT NULL REFERENCES oracles(oracle_id),
    set_id TEXT NOT NULL REFERENCES sets(id),
    illustration_id TEXT NOT NULL,
    language TEXT NOT NULL,
    collector_number INTEGER NOT NULL,
    suffix TEXT,
    rarity TEXT,
    source TEXT NOT NULL,
    image TEXT,
    image_status TEXT NOT NULL,
    finishes_json TEXT,
    finishes_known INTEGER NOT NULL,
    finishes_inferred INTEGER NOT NULL,
    is_overnumbered INTEGER NOT NULL,
    is_alternate_art INTEGER NOT NULL,
    is_signed INTEGER NOT NULL,
    is_full_art INTEGER NOT NULL,
    is_oversized INTEGER NOT NULL,
    promo_types_json TEXT,
    artists_json TEXT,
    is_tournament_legal INTEGER NOT NULL,
    raw_json TEXT NOT NULL
);

CREATE TABLE printing_identifiers (
    printing_id TEXT NOT NULL REFERENCES printings(id),
    provider TEXT NOT NULL,
    external_id TEXT NOT NULL,
    PRIMARY KEY (printing_id, provider, external_id)
);

CREATE TABLE products (
    id TEXT PRIMARY KEY,
    uuid TEXT NOT NULL UNIQUE,
    set_id TEXT NOT NULL REFERENCES sets(id),
    category TEXT NOT NULL,
    name TEXT NOT NULL,
    release_date TEXT,
    contents_status TEXT NOT NULL,
    tcgplayer_product_ids_json TEXT,
    cardmarket_product_ids_json TEXT,
    raw_json TEXT NOT NULL
);

CREATE TABLE product_contents (
    product_id TEXT NOT NULL REFERENCES products(id),
    seq INTEGER NOT NULL,
    kind TEXT NOT NULL,
    ref_id TEXT,
    count INTEGER,
    label TEXT,
    raw_json TEXT NOT NULL,
    PRIMARY KEY (product_id, seq)
);

CREATE TABLE ban_events (
    event_id TEXT NOT NULL,
    format_id TEXT NOT NULL REFERENCES formats(id),
    oracle_id TEXT NOT NULL REFERENCES oracles(oracle_id),
    card_name TEXT NOT NULL,
    effective_date TEXT NOT NULL,
    announced_date TEXT,
    action TEXT NOT NULL,
    notes TEXT,
    source_url TEXT,
    PRIMARY KEY (event_id, format_id, oracle_id)
);

CREATE TABLE errata (
    id TEXT PRIMARY KEY,
    document TEXT NOT NULL,
    language TEXT NOT NULL,
    card_id TEXT REFERENCES cards(id),
    oracle_id TEXT REFERENCES oracles(oracle_id),
    set_id TEXT REFERENCES sets(id),
    name TEXT NOT NULL,
    published_at TEXT,
    before_text TEXT,
    after_text TEXT,
    source_url TEXT,
    raw_json TEXT NOT NULL
);

CREATE TABLE rulings (
    id TEXT PRIMARY KEY,
    document TEXT NOT NULL,
    section TEXT,
    published_at TEXT,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    source_url TEXT,
    cards_json TEXT,
    oracle_ids_json TEXT,
    raw_json TEXT NOT NULL
);

CREATE TABLE ruling_oracles (
    ruling_id TEXT NOT NULL REFERENCES rulings(id),
    oracle_id TEXT NOT NULL REFERENCES oracles(oracle_id),
    PRIMARY KEY (ruling_id, oracle_id)
);

CREATE TABLE uuids (
    kind TEXT NOT NULL,
    uuid TEXT NOT NULL,
    status TEXT NOT NULL,
    record_id TEXT,
    oracle_id TEXT,
    aliases_json TEXT,
    successors_json TEXT,
    PRIMARY KEY (kind, uuid)
);

CREATE INDEX idx_cards_oracle_id ON cards(oracle_id);
CREATE INDEX idx_cards_set_id ON cards(set_id);
CREATE INDEX idx_cards_name ON cards(name);
CREATE INDEX idx_cards_type ON cards(type);
CREATE INDEX idx_printings_card_id ON printings(card_id);
CREATE INDEX idx_printings_oracle_id ON printings(oracle_id);
CREATE INDEX idx_printings_set_id ON printings(set_id);
CREATE INDEX idx_printings_illustration_id ON printings(illustration_id);
CREATE INDEX idx_printings_language ON printings(language);
CREATE INDEX idx_printing_identifiers_lookup ON printing_identifiers(provider, external_id);
CREATE INDEX idx_products_set_id ON products(set_id);
CREATE INDEX idx_products_category ON products(category);
CREATE INDEX idx_card_legalities_format_status ON card_legalities(format_id, status);
CREATE INDEX idx_ban_events_oracle_id ON ban_events(oracle_id);
CREATE INDEX idx_errata_oracle_id ON errata(oracle_id);
CREATE INDEX idx_errata_card_id ON errata(card_id);
CREATE INDEX idx_ruling_oracles_oracle_id ON ruling_oracles(oracle_id);
CREATE INDEX idx_uuids_record_id ON uuids(kind, record_id);
"""


def _j(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _jopt(value: Any) -> str | None:
    if value is None:
        return None
    return _j(value)


def _populate(conn: sqlite3.Connection, docs: dict[str, dict[str, Any]]) -> None:
    sets_data: dict[str, dict[str, Any]] = docs["AllSets.json"]["data"]
    oracles_data: dict[str, dict[str, Any]] = docs["AllOracles.json"]["data"]
    cards_data: dict[str, dict[str, Any]] = docs["AllCards.json"]["data"]
    printings_data: dict[str, dict[str, Any]] = docs["AllPrintings.json"]["data"]
    products_data: dict[str, dict[str, Any]] = docs["AllProducts.json"]["data"]
    legality_data: dict[str, Any] = docs["Legality.json"]["data"]
    uuids_data: dict[str, dict[str, dict[str, Any]]] = docs["Uuids.json"]["data"]
    rules_data: dict[str, Any] | None = docs.get("AllRules.json", {}).get("data")

    # 1. meta
    meta = docs["AllSets.json"]["meta"]
    for key in sorted(meta):
        val = meta[key]
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?)",
            (key, val if isinstance(val, str) else _j(val)),
        )

    # 2. sets & set_releases (parents first so foreign keys validate)
    ordered_sets = sorted(sets_data.items(), key=lambda kv: (1 if kv[1].get("parent") else 0, kv[0]))
    for sid, s in ordered_sets:
        conn.execute(
            """INSERT INTO sets (
                id, uuid, type, collector_number_max, parent, card_data_status,
                card_count, printing_count, languages_json,
                tcgplayer_group_ids_json, cardmarket_expansion_ids_json, raw_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                sid,
                s["uuid"],
                s["type"],
                s.get("collectorNumberMax"),
                s.get("parent"),
                s.get("cardDataStatus"),
                s["cardCount"],
                s["printingCount"],
                _j(s["languages"]),
                _jopt(s.get("tcgplayerGroupIds")),
                _jopt(s.get("cardmarketExpansionIds")),
                _j(s),
            ),
        )
        for rel in sorted(s.get("releases", []), key=lambda r: r["language"]):
            conn.execute(
                """INSERT INTO set_releases (
                    set_id, language, name, release_date, source_url, key_art_url
                ) VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    sid,
                    rel["language"],
                    rel["name"],
                    rel.get("releaseDate"),
                    rel.get("source"),
                    (rel.get("keyArt") or {}).get("url"),
                ),
            )

    # 3. formats
    for fid, fmt in sorted(legality_data.get("formats", {}).items()):
        conn.execute(
            """INSERT INTO formats (id, name, region, release_language, raw_json)
               VALUES (?, ?, ?, ?, ?)""",
            (
                fid,
                fmt["name"],
                fmt.get("region"),
                fmt.get("releaseLanguage"),
                _j(fmt),
            ),
        )

    # 4. oracles & card_legalities
    for oid, o in sorted(oracles_data.items()):
        conn.execute(
            """INSERT INTO oracles (
                oracle_id, name, subtitle, type, super_types_json, domains_json,
                energy, power, might, might_bonus, tags_json, text, effect,
                keywords_json, orientation, layout, is_tournament_legal,
                first_released_at, raw_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                oid,
                o["name"],
                o.get("subtitle"),
                o.get("type"),
                _jopt(o.get("superTypes")),
                _jopt(o.get("domains")),
                o.get("energy"),
                o.get("power"),
                o.get("might"),
                o.get("mightBonus"),
                _jopt(o.get("tags")),
                o.get("text"),
                o.get("effect"),
                _jopt(o.get("keywords")),
                o.get("orientation"),
                o.get("layout"),
                int(bool(o["isTournamentLegal"])),
                o.get("firstReleasedAt"),
                _j(o),
            ),
        )
        for fid, status in sorted(o.get("legalities", {}).items()):
            conn.execute(
                "INSERT INTO card_legalities (oracle_id, format_id, status) VALUES (?, ?, ?)",
                (oid, fid, status),
            )

    # 5. cards, card_names, card_texts
    for cid, c in sorted(cards_data.items()):
        conn.execute(
            """INSERT INTO cards (
                id, uuid, oracle_id, set_id, number, name, subtitle, type,
                super_types_json, domains_json, energy, power, might, might_bonus,
                tags_json, text, effect, keywords_json, orientation, layout,
                is_tournament_legal, raw_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                cid,
                c["uuid"],
                c["oracleId"],
                c["set"],
                c["number"],
                c["name"],
                c.get("subtitle"),
                c.get("type"),
                _jopt(c.get("superTypes")),
                _jopt(c.get("domains")),
                c.get("energy"),
                c.get("power"),
                c.get("might"),
                c.get("mightBonus"),
                _jopt(c.get("tags")),
                c.get("text"),
                c.get("effect"),
                _jopt(c.get("keywords")),
                c.get("orientation"),
                c["layout"],
                int(bool(c["isTournamentLegal"])),
                _j(c),
            ),
        )
        names = c.get("names") or {"en": c["name"]}
        subtitles = c.get("subtitles") or ({"en": c["subtitle"]} if c.get("subtitle") else {})
        for lang in sorted(names):
            conn.execute(
                "INSERT INTO card_names (card_id, language, name, subtitle) VALUES (?, ?, ?, ?)",
                (cid, lang, names[lang], subtitles.get(lang)),
            )
        texts = c.get("texts") or ({"en": c["text"]} if c.get("text") else {})
        effects = c.get("effects") or ({"en": c["effect"]} if c.get("effect") else {})
        for lang in sorted(set(texts) | set(effects)):
            conn.execute(
                "INSERT INTO card_texts (card_id, language, text, effect) VALUES (?, ?, ?, ?)",
                (cid, lang, texts.get(lang), effects.get(lang)),
            )

    # 6. printings & printing_identifiers
    for pid, p in sorted(printings_data.items()):
        conn.execute(
            """INSERT INTO printings (
                id, uuid, card_id, oracle_id, set_id, illustration_id, language,
                collector_number, suffix, rarity, source, image, image_status,
                finishes_json, finishes_known, finishes_inferred,
                is_overnumbered, is_alternate_art, is_signed, is_full_art, is_oversized,
                promo_types_json, artists_json, is_tournament_legal, raw_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                pid,
                p["uuid"],
                p["number"],
                p["oracleId"],
                p["set"],
                p["illustrationId"],
                p["language"],
                p["collectorNumber"],
                p.get("suffix"),
                p.get("rarity"),
                p["source"],
                p.get("image"),
                p["imageStatus"],
                _jopt(p.get("finishes")),
                int(bool(p["finishesKnown"])),
                int(bool(p.get("finishesInferred", False))),
                int(bool(p["isOvernumbered"])),
                int(bool(p["isAlternateArt"])),
                int(bool(p["isSigned"])),
                int(bool(p["isFullArt"])),
                int(bool(p["isOversized"])),
                _jopt(p.get("promoTypes")),
                _jopt(p.get("artists")),
                int(bool(p["isTournamentLegal"])),
                _j(p),
            ),
        )
        idents = p.get("identifiers", {})
        ident_rows: list[tuple[str, str, str]] = []
        if idents.get("galleryId"):
            ident_rows.append((pid, "galleryId", str(idents["galleryId"])))
        if idents.get("publicCode"):
            ident_rows.append((pid, "publicCode", str(idents["publicCode"])))
        for tid in sorted(idents.get("tcgplayerProductIds", [])):
            ident_rows.append((pid, "tcgplayerProductId", str(tid)))
        for cmid in sorted(idents.get("cardmarketProductIds", [])):
            ident_rows.append((pid, "cardmarketProductId", str(cmid)))
        if idents.get("cardmarketMetacardId") is not None:
            ident_rows.append((pid, "cardmarketMetacardId", str(idents["cardmarketMetacardId"])))
        for row in sorted(set(ident_rows)):
            conn.execute(
                "INSERT INTO printing_identifiers (printing_id, provider, external_id) VALUES (?, ?, ?)",
                row,
            )

    # 7. products & product_contents
    for prod_id, prod in sorted(products_data.items()):
        idents = prod.get("identifiers", {})
        conn.execute(
            """INSERT INTO products (
                id, uuid, set_id, category, name, release_date, contents_status,
                tcgplayer_product_ids_json, cardmarket_product_ids_json, raw_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                prod_id,
                prod["uuid"],
                prod["set"],
                prod["category"],
                prod["name"],
                prod.get("releaseDate"),
                prod["contentsStatus"],
                _jopt(idents.get("tcgplayerProductIds")),
                _jopt(idents.get("cardmarketProductIds")),
                _j(prod),
            ),
        )
        contents = prod.get("contents") or {}
        seq = 0
        for kind in ("products", "cards", "pool", "other"):
            for item in contents.get(kind, []):
                ref_id = item.get("id") or item.get("printing") or item.get("card") or item.get("set")
                label = item.get("name") or item.get("note")
                conn.execute(
                    """INSERT INTO product_contents (
                        product_id, seq, kind, ref_id, count, label, raw_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (prod_id, seq, kind, ref_id, item.get("count"), label, _j(item)),
                )
                seq += 1

    # 8. ban_events
    for ev in legality_data.get("events", []):
        for fid in sorted(ev.get("formats", [])):
            for entry in sorted(ev.get("entries", []), key=lambda x: x["oracleId"]):
                conn.execute(
                    """INSERT INTO ban_events (
                        event_id, format_id, oracle_id, card_name,
                        effective_date, announced_date, action, notes, source_url
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        ev["id"],
                        fid,
                        entry["oracleId"],
                        entry["name"],
                        ev["effectiveDate"],
                        ev.get("announcedDate"),
                        ev["action"],
                        ev.get("notes"),
                        ev.get("sourceUrl"),
                    ),
                )

    # 9. errata & rulings (when AllRules.json is present)
    if rules_data is not None:
        for err in sorted(rules_data.get("errata", {}).get("entries", []), key=lambda x: x["id"]):
            conn.execute(
                """INSERT INTO errata (
                    id, document, language, card_id, oracle_id, set_id,
                    name, published_at, before_text, after_text, source_url, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    err["id"],
                    err["document"],
                    err["language"],
                    err.get("card"),
                    err.get("oracleId"),
                    err.get("set"),
                    err["name"],
                    err.get("publishedAt"),
                    err.get("before"),
                    err.get("after"),
                    err.get("source"),
                    _j(err),
                ),
            )
        for rul in sorted(rules_data.get("rulings", {}).get("rulings", []), key=lambda x: x["id"]):
            conn.execute(
                """INSERT INTO rulings (
                    id, document, section, published_at, question, answer,
                    source_url, cards_json, oracle_ids_json, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    rul["id"],
                    rul["document"],
                    rul.get("section"),
                    rul.get("publishedAt"),
                    rul["question"],
                    rul["answer"],
                    rul.get("source"),
                    _jopt(rul.get("cards")),
                    _jopt(rul.get("oracleIds")),
                    _j(rul),
                ),
            )
            for oid in sorted(set(rul.get("oracleIds", []))):
                conn.execute(
                    "INSERT INTO ruling_oracles (ruling_id, oracle_id) VALUES (?, ?)",
                    (rul["id"], oid),
                )

    # 10. uuids
    for kind, entries in sorted(uuids_data.items()):
        for u, entry in sorted(entries.items()):
            status = entry.get("status", "live")
            conn.execute(
                """INSERT INTO uuids (
                    kind, uuid, status, record_id, oracle_id, aliases_json, successors_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    kind,
                    u,
                    status,
                    entry.get("id"),
                    entry.get("oracleId"),
                    _jopt(entry.get("aliases")),
                    _jopt(entry.get("successors")),
                ),
            )


def build_sqlite(docs: dict[str, dict[str, Any]]) -> bytes:
    """Build and verify a deterministic SQLite database from release documents, returning raw SQLite bytes."""
    with tempfile.TemporaryDirectory(prefix="rbjson-sqlite-") as tmp:
        db_path = Path(tmp) / "rbjson.sqlite"
        conn = sqlite3.connect(db_path)
        try:
            conn.execute("PRAGMA page_size = 4096;")
            conn.execute("PRAGMA journal_mode = DELETE;")
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.executescript(SCHEMA_SQL)
            with conn:
                _populate(conn, docs)
            integrity = [row[0] for row in conn.execute("PRAGMA integrity_check;").fetchall()]
            if integrity != ["ok"]:
                raise RuntimeError(f"SQLite integrity_check failed: {integrity}")
            fk_issues = conn.execute("PRAGMA foreign_key_check;").fetchall()
            if fk_issues:
                raise RuntimeError(f"SQLite foreign_key_check failed ({len(fk_issues)} issues): {fk_issues[:5]}")
            conn.execute("VACUUM;")
        finally:
            conn.close()
        return db_path.read_bytes()


def build_sqlite_gz(docs: dict[str, dict[str, Any]]) -> bytes:
    """Return gzip-compressed deterministic SQLite database bytes (mtime=0)."""
    return gzip.compress(build_sqlite(docs), mtime=0)


def main() -> None:
    import build

    ap = argparse.ArgumentParser(description="Build deterministic rbjson.sqlite.gz bundle.")
    ap.add_argument("--version", default="0.0.0-dev")
    ap.add_argument("--date", type=datetime.date.fromisoformat, help="meta.date override")
    ap.add_argument("--output", type=Path, default=build.DIST / "rbjson.sqlite.gz")
    args = ap.parse_args()

    meta = {"version": args.version, "date": args.date.isoformat() if args.date else build.data_date()}
    docs = build.outputs(
        rbjson.load_sets(),
        rbjson.load_cards(),
        rbjson.load_sealed(),
        uuids.load(),
        meta,
        rules=rbjson.load_rules(),
        translations=rbjson.load_translations(),
        legality_data=legality.load(),
        sources_doc=sources.load(),
    )
    packed = build_sqlite_gz(docs)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(packed)
    print(f"{args.output}: written ({len(packed):,} bytes gzipped)")


if __name__ == "__main__":
    main()
