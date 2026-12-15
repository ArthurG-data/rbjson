"""Build data/translations.json (published as AllTranslations.json) from mappings/translations.json,
sets/sets.json, and data/cards/*.json.

    uv run python tools/build_translations.py

Combines:
- ``vocabularies``: curated closed-vocabulary labels (type, superTypes, domains, rarity, orientation,
  setType, finishes, tags) plus canonical keywords mined deterministically from localized card rules text.
- ``sets``: localized release names per set code.
- ``oracles``: aggregated per-oracleId localized names, subtitles, rules texts, Equipment effects, and tags
  across all printed languages.
"""
from __future__ import annotations

import collections
import copy
import json
import re
from collections.abc import Mapping
from typing import TypeVar

import keywords
import rbjson

_V = TypeVar("_V")

CURATED = rbjson.ROOT / "mappings" / "translations.json"
OUT = rbjson.TRANSLATIONS
KEYWORD_SHARE = 0.75

_BRACKET = re.compile(r"\[([^\[\]]+)\]")
# Strip trailing numeric parameter (English "[Assault 2]" or Chinese "[强攻2]" / "[燃烧3]").
_TRAIL_NUM = re.compile(r"\s*\d+$")
_SYNTAX = frozenset({">", ">>"})


def _lang_order(langs) -> list[str]:
    return sorted(langs, key=lambda code: (0 if code == "en" else 1, code))


def _ordered_by_lang(mapping: Mapping[str, _V]) -> dict[str, _V]:
    return {lang: mapping[lang] for lang in _lang_order(mapping)}


def _bracket_tokens(text: str | None) -> list[str]:
    if not text:
        return []
    body = keywords.strip_reminder(text)
    return [tok.strip() for tok in _BRACKET.findall(body) if tok.strip() not in _SYNTAX]


def mine_keyword_translations(files: dict[str, dict]) -> dict[str, dict[str, str]]:
    """Mine {lang: {canonical EN keyword: localized keyword}} from cards with aligned EN + localized text."""
    seen: dict[str, dict[str, collections.Counter]] = collections.defaultdict(
        lambda: collections.defaultdict(collections.Counter)
    )
    for body in files.values():
        for card in body["cards"]:
            for singular, plural in (("text", "texts"), ("effect", "effects")):
                en_text = card.get(singular)
                loc_map = card.get(plural)
                if not en_text or not loc_map:
                    continue
                en_tokens = _bracket_tokens(en_text)
                if not en_tokens:
                    continue
                for lang, loc_text in loc_map.items():
                    if lang == "en" or not loc_text:
                        continue
                    loc_tokens = _bracket_tokens(loc_text)
                    if len(loc_tokens) != len(en_tokens):
                        continue
                    for en_tok, loc_tok in zip(en_tokens, loc_tokens, strict=True):
                        canon = keywords.extract(f"[{en_tok}]")
                        if not canon:
                            continue
                        base_loc = _TRAIL_NUM.sub("", loc_tok).strip()
                        if base_loc:
                            seen[lang][canon[0]][base_loc] += 1
    out: dict[str, dict[str, str]] = {}
    for lang, by_kw in sorted(seen.items()):
        lang_out: dict[str, str] = {}
        for kw, counts in sorted(by_kw.items()):
            top, n = counts.most_common(1)[0]
            if n >= KEYWORD_SHARE * sum(counts.values()):
                lang_out[kw] = top
        if lang_out:
            out[lang] = lang_out
    return out


def build(sets: list[dict], files: dict[str, dict], curated: dict | None = None) -> dict:
    """Build the data/translations.json document from sets, cards, and curated vocabulary translations."""
    vocabularies = copy.deepcopy(curated if curated is not None else json.loads(CURATED.read_text(encoding="utf-8")))

    # Languages with printings in the dataset.
    langs = {rbjson.language(p) for body in files.values() for c in body["cards"] for p in c["printings"]}
    languages = _lang_order(langs)

    # English canonical keywords and all observed tags.
    vocabularies.setdefault("en", {})["keywords"] = {
        kw: kw for kw in sorted(keywords.CANONICAL_KEYWORDS.values())
    }
    all_tags = sorted({t for body in files.values() for c in body["cards"] for t in c.get("tags", [])})
    if all_tags:
        vocabularies["en"]["tags"] = {t: t for t in all_tags}

    # Merge mined localized keywords (curated entries take precedence if explicitly specified).
    for lang, mined in mine_keyword_translations(files).items():
        existing = vocabularies.setdefault(lang, {}).get("keywords", {})
        vocabularies[lang]["keywords"] = {**mined, **existing}

    ordered_vocabs = {
        lang: {vocab: dict(sorted(entries.items())) for vocab, entries in sorted(vocabs.items())}
        for lang, vocabs in sorted(vocabularies.items(), key=lambda kv: (0 if kv[0] == "en" else 1, kv[0]))
    }

    # Localized set names from sets/sets.json releases.
    sets_out: dict[str, dict[str, str]] = {}
    for s in sorted(sets, key=lambda x: x["id"]):
        rel_names = {r["language"]: r["name"] for r in s["releases"]}
        sets_out[s["id"]] = _ordered_by_lang(rel_names)

    # Order cards by sets.json order (non-promo sets before promo sets) so original prints win ties.
    set_rank = {s["id"]: (1 if s["type"] == "promo" else 0, idx) for idx, s in enumerate(sets)}
    by_oracle: dict[str, list[tuple[tuple[int, int], dict]]] = collections.defaultdict(list)
    for stem, body in files.items():
        rank = set_rank.get(stem, (2, 9999))
        for card in body["cards"]:
            oid = card.get("oracleId") or rbjson.oracle_id(card)
            by_oracle[oid].append((rank, card))

    oracles_out: dict[str, dict] = {}
    for oid in sorted(by_oracle):
        cards_of_oracle = [c for _, c in sorted(by_oracle[oid], key=lambda pair: (pair[0], pair[1]["number"]))]
        names: dict[str, str] = {}
        subtitles: dict[str, str] = {}
        texts: dict[str, str] = {}
        effects: dict[str, str] = {}
        best_tags: list[str] = []

        for card in cards_of_oracle:
            names.setdefault("en", card["name"])
            for lang, val in card.get("names", {}).items():
                names.setdefault(lang, val)
            if card.get("subtitle"):
                subtitles.setdefault("en", card["subtitle"])
            for lang, val in card.get("subtitles", {}).items():
                subtitles.setdefault(lang, val)
            if card.get("text"):
                texts.setdefault("en", card["text"])
            for lang, val in card.get("texts", {}).items():
                texts.setdefault(lang, val)
            if card.get("effect"):
                effects.setdefault("en", card["effect"])
            for lang, val in card.get("effects", {}).items():
                effects.setdefault(lang, val)
            tags = card.get("tags", [])
            if len(tags) > len(best_tags):
                best_tags = list(tags)

        entry: dict = {"names": _ordered_by_lang(names)}
        if subtitles:
            entry["subtitles"] = _ordered_by_lang(subtitles)
        if texts:
            entry["texts"] = _ordered_by_lang(texts)
        if effects:
            entry["effects"] = _ordered_by_lang(effects)
        if best_tags:
            tag_langs: dict[str, list[str]] = {"en": best_tags}
            for lang in languages:
                if lang == "en":
                    continue
                vocab_tags = ordered_vocabs.get(lang, {}).get("tags", {})
                if any(t in vocab_tags for t in best_tags):
                    tag_langs[lang] = list(dict.fromkeys(vocab_tags.get(t, t) for t in best_tags))
            entry["tags"] = _ordered_by_lang(tag_langs)
        oracles_out[oid] = entry

    doc = {
        "languages": languages,
        "vocabularies": ordered_vocabs,
        "sets": sets_out,
        "oracles": oracles_out,
    }
    flat_cards = rbjson.flatten(sets, files)["cards"]
    errors = rbjson.validate_translations(doc, flat_cards, sets)
    if errors:
        raise ValueError("translations.schema.json failed:\n" + "\n".join(errors[:15]))
    return doc


def main() -> None:
    sets, files = rbjson.load_sets(), rbjson.load_cards()
    doc = build(sets, files)
    rbjson.dump(OUT, doc)
    kw_counts = {lang: len(v.get("keywords", {})) for lang, v in doc["vocabularies"].items()}
    print(f"data/translations.json written: {len(doc['languages'])} languages ({', '.join(doc['languages'])}), "
          f"{len(doc['sets'])} sets, {len(doc['oracles'])} oracles, keywords={kw_counts}")


if __name__ == "__main__":
    main()
