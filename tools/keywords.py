"""Clean Riot card text HTML, catalog inline symbols, and extract canonical Riftbound keywords.

Riot's card gallery (playriftbound.com/<locale>/card-gallery) stores each card's rules text in
``text.richText.body`` and an Equipment card's attached-unit granted effect in ``effect.richText.body``.
The HTML uses a small tag set (``<p>``, ``<br />``, ``<ul><li>``), HTML entities (``&gt;``, ``&quot;``),
inline symbol tokens (``:rb_might:``, ``:rb_exhaust:``, ``:rb_rune_fury:``, ``:rb_energy_1:``, ...),
and bracketed keyword/syntax markers (``[Reaction]``, ``[Assault 2]``, ``[Empowered][>]``).

``clean_text`` converts that HTML to plain text with canonical inline ``:rb_*`` symbols preserved and
modal bullet items rendered as ``• ...`` lines. ``extract`` deterministically pulls sorted, deduplicated
canonical keyword names from English ``text`` and ``effect``, ignoring parenthetical reminder text so
cards that mention a token's or keyword's reminder text (and alt-arts that omit reminder text) agree.
"""
from __future__ import annotations

import html
import re

# Canonical inline symbol tokens observed in Riot's gallery rich text.
KNOWN_SYMBOLS: dict[str, dict] = {
    ":rb_might:": {"label": "Might", "category": "might"},
    ":rb_exhaust:": {"label": "Exhaust", "category": "action"},
    ":rb_rune_rainbow:": {"label": "Any Domain Power", "category": "power", "domain": "any"},
    ":rb_rune_fury:": {"label": "Fury Power", "category": "power", "domain": "fury"},
    ":rb_rune_calm:": {"label": "Calm Power", "category": "power", "domain": "calm"},
    ":rb_rune_mind:": {"label": "Mind Power", "category": "power", "domain": "mind"},
    ":rb_rune_body:": {"label": "Body Power", "category": "power", "domain": "body"},
    ":rb_rune_order:": {"label": "Order Power", "category": "power", "domain": "order"},
    ":rb_rune_chaos:": {"label": "Chaos Power", "category": "power", "domain": "chaos"},
    ":rb_energy_0:": {"label": "0 Energy", "category": "energy", "value": 0},
    ":rb_energy_1:": {"label": "1 Energy", "category": "energy", "value": 1},
    ":rb_energy_2:": {"label": "2 Energy", "category": "energy", "value": 2},
    ":rb_energy_3:": {"label": "3 Energy", "category": "energy", "value": 3},
    ":rb_energy_4:": {"label": "4 Energy", "category": "energy", "value": 4},
    ":rb_energy_5:": {"label": "5 Energy", "category": "energy", "value": 5},
    ":rb_energy_6:": {"label": "6 Energy", "category": "energy", "value": 6},
    ":rb_energy_7:": {"label": "7 Energy", "category": "energy", "value": 7},
    ":rb_energy_8:": {"label": "8 Energy", "category": "energy", "value": 8},
    ":rb_energy_12:": {"label": "12 Energy", "category": "energy", "value": 12},
}

# Canonical Riftbound keywords recognized in Riot's English card text (base name -> display name).
# Parameterized keywords like [Assault 2], [Shield 3], [Deflect 2], [Burn 7], [Level 6], [Hunt 2],
# [Disarm 2], [Predict 5] normalize to their canonical base name.
CANONICAL_KEYWORDS: dict[str, str] = {
    "accelerate": "Accelerate",
    "action": "Action",
    "add": "Add",
    "ambush": "Ambush",
    "assault": "Assault",
    "backline": "Backline",
    "buff": "Buff",
    "burn": "Burn",
    "deathknell": "Deathknell",
    "deflect": "Deflect",
    "deploy": "Deploy",
    "disarm": "Disarm",
    "empower": "Empower",
    "empowered": "Empowered",
    "equip": "Equip",
    "flow": "Flow",
    "ganking": "Ganking",
    "hidden": "Hidden",
    "hunt": "Hunt",
    "legion": "Legion",
    "level": "Level",
    "mighty": "Mighty",
    "predict": "Predict",
    "quick-draw": "Quick-Draw",
    "reaction": "Reaction",
    "repeat": "Repeat",
    "shield": "Shield",
    "show off": "Show Off",
    "stun": "Stun",
    "tank": "Tank",
    "temporary": "Temporary",
    "unique": "Unique",
    "vision": "Vision",
    "weaponmaster": "Weaponmaster",
}

# Bracketed markers in Riot's rich text that are syntax/placeholders rather than keywords.
IGNORED_TOKENS: frozenset[str] = frozenset({">", ">>", "no text"})

_BR = re.compile(r"<br\s*/?>", re.I)
_LI_OPEN = re.compile(r"<li(?:\s[^>]*)?>", re.I)
_BLOCK_CLOSE = re.compile(r"</(?:p|li|ul|ol|div|h[1-6]|tr)>", re.I)
_TAG = re.compile(r"<[^>]+>")
_PARENS = re.compile(r"\([^()]*\)|（[^（）]*）")
_BRACKET = re.compile(r"\[([^\[\]]+)\]")
_PARAM_SUFFIX = re.compile(r"\s+\d+$")
_SYMBOL = re.compile(r":rb_[a-z0-9_]+:")
_NO_TEXT = re.compile(r"^\[(?:no\s+text|无文本)\]$", re.I)


def clean_text(raw: str | None) -> str | None:
    """Convert Riot gallery HTML rich text to clean plain text with inline ``:rb_*`` symbols intact.
    Returns None for empty text or Riot's ``[NO TEXT]`` / ``[无文本]`` placeholders."""
    if not raw:
        return None
    s = _BR.sub("\n", raw)
    s = _LI_OPEN.sub("\n• ", s)
    s = _BLOCK_CLOSE.sub("\n", s)
    s = _TAG.sub("", s)
    s = html.unescape(s).replace("\xa0", " ")
    lines = [" ".join(line.split()) for line in s.splitlines()]
    cleaned = "\n".join(line for line in lines if line)
    if not cleaned or _NO_TEXT.match(cleaned):
        return None
    return cleaned


def strip_reminder(text: str | None) -> str:
    """Remove parenthetical reminder text ``(...)`` / ``（...）`` and normalize whitespace."""
    if not text:
        return ""
    s = text
    while True:
        nxt = _PARENS.sub("", s)
        if nxt == s:
            break
        s = nxt
    lines = [re.sub(r"\s+([.,;:])", r"\1", " ".join(line.split())) for line in s.splitlines()]
    return "\n".join(line for line in lines if line)


def _normalise_token(raw: str) -> str:
    s = " ".join(raw.strip().split()).replace("’", "'").lower()
    return _PARAM_SUFFIX.sub("", s)


def extract(text: str | None = None, effect: str | None = None) -> list[str]:
    """Return sorted, deduplicated canonical keywords found in English ``text`` and ``effect``."""
    found: set[str] = set()
    for block in (text, effect):
        if not block:
            continue
        body = strip_reminder(block)
        for raw in _BRACKET.findall(body):
            norm = _normalise_token(raw)
            if norm in IGNORED_TOKENS:
                continue
            if norm in CANONICAL_KEYWORDS:
                found.add(CANONICAL_KEYWORDS[norm])
    return sorted(found)


def unknown_tokens(text: str | None = None, effect: str | None = None) -> list[str]:
    """Return sorted unrecognized bracketed tokens (excluding reminder text and IGNORED_TOKENS)."""
    found: set[str] = set()
    for block in (text, effect):
        if not block:
            continue
        body = strip_reminder(block)
        for raw in _BRACKET.findall(body):
            norm = _normalise_token(raw)
            if norm not in IGNORED_TOKENS and norm not in CANONICAL_KEYWORDS:
                found.add(raw.strip())
    return sorted(found)


def extract_symbols(text: str | None = None, effect: str | None = None) -> list[str]:
    """Return sorted, deduplicated ``:rb_*`` symbol tokens found in ``text`` and ``effect``."""
    found: set[str] = set()
    for block in (text, effect):
        if block:
            found.update(_SYMBOL.findall(block))
    return sorted(found)
