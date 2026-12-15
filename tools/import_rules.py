"""Fetch and parse Riot's official Riftbound rules, errata, and FAQ rulings into data/rules/.

    uv run python tools/import_rules.py [--refresh] [--cache .cache/rules]

Reads cached Next.js ``__NEXT_DATA__`` payloads from ``.cache/rules/`` when present; ``--refresh`` fetches
every page from playriftbound.com again. Writes:

- ``data/rules/rules.json`` — Core Rules / Tournament Rules / Patch Notes document registry, core rules
  constants, canonical ``:rb_*:`` inline symbol legend, and canonical keyword list.
- ``data/rules/errata.json`` — All official English and Korean card errata articles parsed into structured
  before/after records mapped to ``card`` and ``oracleId``.
- ``data/rules/rulings.json`` — All official Rules FAQ & Clarifications articles parsed into structured
  Q&A rulings mapped to referenced ``cards`` and ``oracleIds``.
"""
from __future__ import annotations

import argparse
import datetime
import html
import json
import re
from pathlib import Path

import keywords
import net
import rbjson

RULES_DIR = rbjson.ROOT / "data" / "rules"
CACHE_DIR = rbjson.ROOT / ".cache" / "rules"
SITE = "https://playriftbound.com"
RULES_HUB_EN = f"{SITE}/en-us/rules-hub/"
RULES_HUB_KO = f"{SITE}/ko-kr/rules-hub/"
RULES_INDEX_EN = f"{SITE}/en-us/news/rules-and-releases/"

_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.S)
_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}

# Official Riot errata articles (chronological).
ERRATA_SOURCES: tuple[dict, ...] = (
    {
        "id": "errata-ogn",
        "set": "OGN",
        "language": "en",
        "url": f"{SITE}/en-us/news/rules-and-releases/riftbound-origins-card-errata/",
    },
    {
        "id": "errata-sfd",
        "set": "SFD",
        "language": "en",
        "url": f"{SITE}/en-us/news/rules-and-releases/riftbound-spiritforged-errata/",
    },
    {
        "id": "errata-unl",
        "set": "UNL",
        "language": "en",
        "url": f"{SITE}/en-us/news/rules-and-releases/unleashed-errata-updates/",
    },
    {
        "id": "errata-ven",
        "set": "VEN",
        "language": "en",
        "url": f"{SITE}/en-us/news/announcements/vendetta-errata-updates/",
    },
    {
        "id": "errata-rad",
        "set": "RAD",
        "language": "en",
        "url": f"{SITE}/en-us/news/announcements/radiance-errata-updates/",
    },
    {
        "id": "errata-ko-nov2026",
        "language": "ko",
        "url": f"{SITE}/ko-kr/news/announcements/errata-nov-2026/",
    },
)

# Official Riot Rules FAQ & Clarifications articles (chronological).
FAQ_SOURCES: tuple[dict, ...] = (
    {
        "id": "faq-ogn",
        "set": "OGN",
        "language": "en",
        "url": f"{SITE}/en-us/news/rules-and-releases/riftbound-origins-faq/",
    },
    {
        "id": "faq-sfd",
        "set": "SFD",
        "language": "en",
        "url": f"{SITE}/en-us/news/rules-and-releases/riftbound-spiritforged-faq/",
    },
    {
        "id": "faq-unl",
        "set": "UNL",
        "language": "en",
        "url": f"{SITE}/en-us/news/rules-and-releases/unleashed-rules-faq-and-clarifications/",
    },
    {
        "id": "faq-ven",
        "set": "VEN",
        "language": "en",
        "url": f"{SITE}/en-us/news/rules-and-releases/vendetta-rules-faq-and-clarifications/",
    },
    {
        "id": "faq-rad",
        "set": "RAD",
        "language": "en",
        "url": f"{SITE}/en-us/news/organizedplay/radiance-rules-faq-and-clarifications/",
    },
)

SET_HEADING_MAP: dict[str, str] = {
    "origins": "OGN",
    "origins cards": "OGN",
    "spiritforged": "SFD",
    "spiritforged cards": "SFD",
    "unleashed": "UNL",
    "unleashed cards": "UNL",
    "vendetta": "VEN",
    "vendetta cards": "VEN",
    "radiance": "RAD",
    "radiance cards": "RAD",
    "스피릿포지드": "SFD",
    "오리진 - 증명의 전장": "OGS",
    "오리진 - 주 세트": "OGN",
}

# Known errata article title quirks where Riot shortened or slightly altered a card's gallery name.
ERRATA_NAME_ALIASES: dict[str, str] = {
    "dark child, starter": "dark child",
    "dreaming tree": "the dreaming tree",
    "leblanc, deceiver": "deceiver",
}

# Korean errata headings for sets whose Korean gallery printings are not yet merged (e.g. Spiritforged),
# mapped to their canonical English folded name so every official errata entry resolves to its oracleId.
KO_ERRATA_EN_ALIASES: dict[str, str] = {
    "요네검사": "yone, blademaster",
    "공격예고": "called shot",
}

# Game-rules terms, keywords, zones, domains, and token types that should never be matched as card names
# when scanning FAQ text (even when capitalized at the start of a sentence or as a keyword).
_AMBIGUOUS_TERMS: frozenset[str] = frozenset({
    "accelerate", "action", "add", "ambush", "assault", "backline", "banish", "base", "battlefield",
    "body", "bomb", "brush", "buff", "burn", "calm", "card", "chain", "champion", "chaos", "cleanup",
    "combat", "conquer", "counter", "damage", "deathknell", "deck", "deflect", "deploy", "disarm",
    "discard", "domain", "draw", "empower", "empowered", "energy", "equip", "equipment", "exhaust",
    "flow", "fury", "ganking", "gear", "gold", "hand", "heal", "hidden", "hold", "hunt", "kill",
    "legend", "legion", "level", "main", "mech", "might", "mighty", "mind", "move", "order", "play",
    "point", "power", "predict", "reaction", "ready", "recall", "recruit", "recycle", "repeat",
    "rune", "sand soldier", "score", "shield", "show off", "showdown", "spell", "spirit", "sprite",
    "stun", "tank", "temporary", "token", "trash", "turn", "unique", "unit", "vision",
    "weaponmaster", "win",
})

CORE_RULES: dict = {
    "deckConstruction": {
        "legends": 1,
        "chosenChampion": 1,
        "mainDeckMin": 40,
        "runeDeckSize": 12,
        "battlefields": 3,
        "sideboardSize": 8,
        "maxCopiesPerCard": 3,
        "domainIdentityRule": "Main Deck and Rune Deck cards must match the Champion Legend's domain(s).",
    },
    "turnPhases": [
        "Awaken",
        "Beginning",
        "Channel",
        "Draw",
        "Action",
        "Ending",
    ],
    "zones": [
        "Main Deck",
        "Rune Deck",
        "Hand",
        "Base",
        "Battlefield",
        "Legend Zone",
        "Champion Zone",
        "Trash",
        "Banishment",
        "Chain",
    ],
    "victoryConditions": [
        "Score 8 Victory Points by conquering and holding battlefields (the 8th point must be scored by holding, or by conquering after scoring every battlefield in the same turn).",
    ],
}


def fetch_next_data(url: str, cache_path: Path | None = None, refresh: bool = False) -> dict:
    """Fetch a playriftbound.com page and return its parsed Next.js ``__NEXT_DATA__`` JSON."""
    def _load() -> dict:
        raw = net.get(url, timeout=60).decode("utf-8")
        m = _NEXT_DATA.search(raw)
        if not m:
            raise ValueError(f"{url}: page has no __NEXT_DATA__ script")
        return json.loads(m.group(1))

    if cache_path is not None:
        return net.cached(cache_path, refresh, _load)
    return _load()


def _page_meta(page_data: dict) -> tuple[str, str | None, list[dict]]:
    blades = page_data["props"]["pageProps"]["page"]["blades"]
    title = ""
    published: str | None = None
    for b in blades:
        if b.get("type") == "articleMasthead":
            title = (b.get("title") or "").strip()
            pub = b.get("publishDate")
            if pub:
                published = pub[:10]
    return title, published, blades


def _rich_bodies(blades: list[dict]) -> list[str]:
    return [(b.get("richText") or {}).get("body") or "" for b in blades if b.get("type") == "articleRichText"]


def _parse_date_en(text: str) -> str | None:
    m = re.search(r"([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})", text)
    if not m:
        return None
    month = _MONTHS.get(m.group(1).lower())
    if not month:
        return None
    return f"{int(m.group(3)):04d}-{month:02d}-{int(m.group(2)):02d}"


def _parse_date_ko(text: str) -> str | None:
    m = re.search(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일", text)
    if not m:
        return None
    return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def _clean_html_block(fragment: str) -> str:
    """Convert an HTML fragment from a Riot article into clean text preserving paragraph/bullet breaks."""
    s = re.sub(r"<br\s*/?>", "\n", fragment, flags=re.I)
    s = re.sub(r"<li(?:\s[^>]*)?>", "\n• ", s, flags=re.I)
    s = re.sub(r"</(?:p|li|ul|ol|div|h[1-6]|tr|blockquote)>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s).replace("\xa0", " ").replace("ʼ", "'").replace("’", "'")
    s = s.replace("“", '"').replace("”", '"')
    lines = [" ".join(line.split()) for line in s.splitlines()]
    return "\n".join(line for line in lines if line)


def _strip_tags_inline(fragment: str) -> str:
    s = html.unescape(re.sub(r"<[^>]+>", "", fragment)).replace("\xa0", " ")
    s = s.replace("ʼ", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    return " ".join(s.split())


def _canonical_url(url: str) -> str:
    url = url.strip()
    if url.startswith("/"):
        return f"{SITE}{url}"
    return url.replace("https://riftbound.leagueoflegends.com/", f"{SITE}/")


def _infer_set_from_text(text: str) -> str | None:
    low = text.lower()
    for token, code in (
        ("radiance", "RAD"), ("레디언스", "RAD"),
        ("vendetta", "VEN"), ("벤데타", "VEN"),
        ("unleashed", "UNL"), ("언리시드", "UNL"),
        ("spiritforged", "SFD"), ("스피릿포지드", "SFD"),
        ("origins", "OGN"), ("오리진", "OGN"),
    ):
        if token in low:
            return code
    return None


def parse_rules_hub(page_data: dict, language: str) -> list[dict]:
    """Extract Core Rules, Tournament Rules, and Patch Notes document entries from a Rules Hub page."""
    _, _, blades = _page_meta(page_data)
    body = "\n".join(_rich_bodies(blades))
    docs: list[dict] = []
    seen_ids: set[str] = set()

    def _add(doc: dict) -> None:
        if doc["id"] not in seen_ids:
            seen_ids.add(doc["id"])
            docs.append(doc)

    # Split by <h3> headings on the Rules Hub page
    sections = re.split(r"<h3[^>]*>(.*?)</h3>", body, flags=re.S | re.I)
    for i in range(1, len(sections), 2):
        heading = _strip_tags_inline(sections[i])
        content = sections[i + 1] if i + 1 < len(sections) else ""
        h_low = heading.lower()
        links = re.findall(r'<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', content, flags=re.S | re.I)
        if "core rules" in h_low or "핵심 규칙" in heading:
            pdf = next((u for u, _ in links if u.lower().endswith(".pdf")), None)
            if pdf:
                updated = _parse_date_ko(content) if language == "ko" else _parse_date_en(content)
                doc = {"id": f"core-rules-{language}", "kind": "core-rules", "title": heading,
                       "url": _canonical_url(pdf), "language": language}
                if updated:
                    doc["updated"] = updated
                _add(doc)
        elif "tournament rules" in h_low or "대회 규정" in heading:
            pdf = next((u for u, _ in links if u.lower().endswith(".pdf")), None)
            if pdf:
                updated = _parse_date_ko(content) if language == "ko" else _parse_date_en(content)
                doc = {"id": f"tournament-rules-{language}", "kind": "tournament-rules", "title": heading,
                       "url": _canonical_url(pdf), "language": language}
                if updated:
                    doc["updated"] = updated
                _add(doc)
        elif "patch notes" in h_low or "패치 노트" in heading:
            for href, label_html in links:
                label = _strip_tags_inline(label_html)
                if not label:
                    continue
                url = _canonical_url(href)
                # KO Rules Hub links to EN patch notes for OGN/SFD/UNL; keep only locale-matching links
                if language == "ko" and "/en-us/" in url:
                    continue
                set_code = _infer_set_from_text(label + " " + url) or "OGN"
                suffix = "" if language == "en" else f"-{language}"
                doc_id = f"patch-notes-{set_code.lower()}{suffix}"
                doc = {"id": doc_id, "kind": "patch-notes", "title": label, "set": set_code,
                       "url": url, "language": language}
                _add(doc)
    return docs


class CardIndex:
    """Lookup index from English and localized card names to canonical card numbers and oracleIds."""

    def __init__(self, files: dict[str, dict]):
        self.by_full_en: dict[str, list[dict]] = {}
        self.by_name_en: dict[str, list[dict]] = {}
        self.by_full_ko: dict[str, list[dict]] = {}
        self.by_name_ko: dict[str, list[dict]] = {}
        self.oracle_to_card: dict[str, str] = {}
        self.all_cards: list[dict] = []

        # Sort so main/earlier sets come first (OGN, OGS, SFD, UNL, VEN, RAD, ...)
        set_order = {"OGN": 0, "OGS": 1, "SFD": 2, "UNL": 3, "VEN": 4, "RAD": 5}
        for stem in sorted(files, key=lambda s: (set_order.get(s, 99), s)):
            for card in files[stem]["cards"]:
                self.all_cards.append(card)
                oid = card.get("oracleId") or rbjson.oracle_id(card)
                self.oracle_to_card.setdefault(oid, card["number"])
                en_name = card["name"]
                en_sub = card.get("subtitle")
                full_en = f"{en_name}, {en_sub}" if en_sub else en_name
                self.by_full_en.setdefault(rbjson.fold(full_en), []).append(card)
                self.by_name_en.setdefault(rbjson.fold(en_name), []).append(card)

                ko_name = (card.get("names") or {}).get("ko")
                if ko_name:
                    ko_sub = (card.get("subtitles") or {}).get("ko")
                    full_ko = f"{ko_name}, {ko_sub}" if ko_sub else ko_name
                    self.by_full_ko.setdefault(self._norm_ko(full_ko), []).append(card)
                    self.by_name_ko.setdefault(self._norm_ko(ko_name), []).append(card)

        # Build regex patterns for scanning English FAQ rulings for referenced cards.
        # Multi-word names match case-insensitively; single-word names match case-sensitively so
        # proper card names ("Abandon", "Mobilize", "Moonfall") match while lowercase prose words do not.
        self._scan_terms: list[tuple[re.Pattern, str, str]] = []
        seen_folded: set[str] = set()
        candidates: list[tuple[str, bool, str, str]] = []
        for card in self.all_cards:
            oid = card.get("oracleId") or rbjson.oracle_id(card)
            canon = self.oracle_to_card[oid]
            name = card["name"]
            sub = card.get("subtitle")
            if sub:
                full = f"{name}, {sub}"
                key = rbjson.fold(full)
                if key not in seen_folded:
                    seen_folded.add(key)
                    candidates.append((full, True, canon, oid))
            else:
                key = rbjson.fold(name)
                if key not in seen_folded and len(name) >= 4 and key not in _AMBIGUOUS_TERMS:
                    seen_folded.add(key)
                    ignore_case = " " in name
                    candidates.append((name, ignore_case, canon, oid))
        candidates.sort(key=lambda t: (-len(t[0]), t[0]))
        for term, ignore_case, canon, oid in candidates:
            flags = re.I if ignore_case else 0
            pat = re.compile(rf"(?<!\w){re.escape(term)}(?!\w)", flags)
            self._scan_terms.append((pat, canon, oid))

    @staticmethod
    def _norm_ko(text: str) -> str:
        s = re.sub(r"\([^)]*\)", "", text)
        return re.sub(r"[\s,·'’\"!?]+", "", s).lower()

    def _pick(self, cards: list[dict], preferred_set: str | None) -> dict:
        if preferred_set:
            for c in cards:
                if c["number"].startswith(f"{preferred_set}-"):
                    return c
        return cards[0]

    def resolve(self, title: str, language: str = "en", preferred_set: str | None = None) -> tuple[str | None, str | None]:
        """Resolve a card name from an errata heading to ``(card_number, oracleId)``."""
        if language == "ko":
            key = self._norm_ko(title)
            cards = self.by_full_ko.get(key) or self.by_name_ko.get(key)
            if not cards and key in KO_ERRATA_EN_ALIASES:
                en_key = rbjson.fold(KO_ERRATA_EN_ALIASES[key])
                cards = self.by_full_en.get(en_key) or self.by_name_en.get(en_key)
            if cards:
                c = self._pick(cards, preferred_set)
                return c["number"], c.get("oracleId") or rbjson.oracle_id(c)
            return None, None

        cleaned = re.sub(r"\s*\([^)]*\)\s*$", "", title).strip()
        folded = rbjson.fold(cleaned)
        folded = ERRATA_NAME_ALIASES.get(folded, folded)
        cards = self.by_full_en.get(folded) or self.by_name_en.get(folded)
        if not cards and "," in folded:
            cards = self.by_full_en.get(folded.replace(",", ""))
        if cards:
            c = self._pick(cards, preferred_set)
            return c["number"], c.get("oracleId") or rbjson.oracle_id(c)
        return None, None

    def find_mentioned(self, text: str) -> tuple[list[str], list[str]]:
        """Find all cards referenced in an English ruling's section/question/answer."""
        norm = text.replace("’", "'").replace("ʼ", "'")
        found: dict[str, str] = {}
        for pat, canon, oid in self._scan_terms:
            if oid not in found and pat.search(norm):
                found[oid] = canon
        if not found:
            return [], []
        cards = sorted(set(found.values()))
        oracles = sorted(found.keys())
        return cards, oracles


def parse_errata_article(meta: dict, page_data: dict, index: CardIndex) -> tuple[dict, list[dict]]:
    """Parse one Riot errata article (EN or KO) into its document record and structured errata entries."""
    title, published, blades = _page_meta(page_data)
    body = "\n".join(_rich_bodies(blades))
    lang = meta["language"]
    url = meta["url"]

    pdf_match = re.search(r'<a[^>]*href="(https?://[^"]+\.pdf)"', body, re.I)
    doc: dict = {
        "id": meta["id"],
        "title": title or meta["id"],
        "publishedAt": published or "2025-10-28",
        "url": url,
        "language": lang,
    }
    if meta.get("set"):
        doc["set"] = meta["set"]
    if pdf_match:
        doc["pdfUrl"] = pdf_match.group(1)
    if lang == "ko":
        updated_ko = _parse_date_ko(body[:400]) or _parse_date_ko(title)
        if updated_ko:
            doc["updated"] = updated_ko

    # Tokenize into headings, paragraphs, lists, and <hr> elements in document order.
    blocks = re.findall(r"<(h[1-6]|p|ul|ol)[^>]*>(.*?)</\1>|(<hr\s*/?>)", body, re.S | re.I)

    current_set = meta.get("set")
    current_name: str | None = None
    mode: str | None = None  # "after" | "before"
    after_lines: list[str] = []
    before_lines: list[str] = []
    entries: list[dict] = []
    seen_ids: dict[str, int] = {}

    def _flush() -> None:
        nonlocal current_name, mode, after_lines, before_lines
        if current_name and after_lines and before_lines:
            card_num, oid = index.resolve(current_name, language=lang, preferred_set=current_set)
            base_slug = rbjson.slug(current_name) or (rbjson.slug(card_num) if card_num else f"entry-{len(entries) + 1}")
            eid = f"{meta['id']}-{base_slug}"
            if eid in seen_ids:
                seen_ids[eid] += 1
                eid = f"{eid}-{seen_ids[eid]}"
            else:
                seen_ids[eid] = 1
            entry: dict = {
                "id": eid,
                "document": meta["id"],
                "language": lang,
                "name": current_name,
                "publishedAt": doc.get("updated") or doc["publishedAt"],
                "before": "\n".join(before_lines),
                "after": "\n".join(after_lines),
                "source": url,
            }
            if current_set:
                entry["set"] = current_set
            if card_num:
                entry["card"] = card_num
            if oid:
                entry["oracleId"] = oid
            entries.append(entry)
        current_name = None
        mode = None
        after_lines = []
        before_lines = []

    new_markers = ("[new text]", "[신규 텍스트]")
    old_markers = ("[old text]", "[기존 텍스트]")

    for tag, inner, hr in blocks:
        if hr:
            _flush()
            continue
        tag = tag.lower()
        text = _clean_html_block(inner)
        if not text:
            continue
        low = text.lower()
        # Check for combined block like "▲\n[OLD TEXT]" (seen in Radiance errata)
        if any(m in low for m in new_markers):
            mode = "after"
            remainder = re.sub(r"^(?:▲\s*)?\[(?:new text|신규 텍스트)\]\s*", "", text, flags=re.I).strip()
            if remainder:
                after_lines.append(remainder)
            continue
        if any(m in low for m in old_markers):
            mode = "before"
            remainder = re.sub(r"^(?:▲\s*)?\[(?:old text|기존 텍스트)\]\s*", "", text, flags=re.I).strip()
            if remainder:
                before_lines.append(remainder)
            continue
        if text.strip() in ("▲", "▼", "—"):
            continue

        # Check set section headers (e.g. <h1>Origins Cards</h1>, <h1>스피릿포지드</h1>)
        if tag in ("h1", "h2", "h3") and low in SET_HEADING_MAP:
            _flush()
            current_set = SET_HEADING_MAP[low]
            continue

        # Card name heading
        if tag in ("h1", "h2"):
            _flush()
            current_name = _strip_tags_inline(inner)
            continue

        if current_name and mode == "after":
            after_lines.append(text)
        elif current_name and mode == "before":
            before_lines.append(text)

    _flush()
    return doc, entries


def _is_bold_paragraph(inner: str) -> bool:
    """Whether a <p> inner HTML is predominantly bold text (question prompt in SFD/UNL/VEN/RAD FAQs)."""
    stripped = re.sub(r"<(?:meta|br\s*/?|img[^>]*)>", "", inner, flags=re.I).strip()
    if not stripped:
        return False
    return bool(re.match(r"^<(?:strong|b)(?:\s[^>]*)?>.*</(?:strong|b)>$", stripped, re.S | re.I))


def _is_bold_italic_header(inner: str) -> bool:
    stripped = inner.strip()
    return bool(
        re.match(r"^<(?:strong|b)[^>]*>\s*<(?:em|i)[^>]*>.*?</(?:em|i)>\s*</(?:strong|b)>$", stripped, re.S | re.I)
        or re.match(r"^<(?:em|i)[^>]*>\s*<(?:strong|b)[^>]*>.*?</(?:strong|b)>\s*</(?:em|i)>$", stripped, re.S | re.I)
    )


def _strip_q_prefix(question: str) -> str:
    return re.sub(r"^Q[:.]\s*", "", question.strip(), flags=re.I).strip()


def _make_ruling(doc: dict, num: int, section: str | None, question: str, answer: str, index: CardIndex) -> dict:
    q = _strip_q_prefix(question)
    a = answer.strip()
    scan_text = "\n".join(filter(None, (section, q, a)))
    cards, oracles = index.find_mentioned(scan_text)
    ruling: dict = {
        "id": f"{doc['id']}-{num:03d}",
        "document": doc["id"],
        "publishedAt": doc["publishedAt"],
        "question": q,
        "answer": a,
        "source": doc["url"],
    }
    if section:
        ruling["section"] = section
    if cards:
        ruling["cards"] = cards
    if oracles:
        ruling["oracleIds"] = oracles
    return ruling


def parse_faq_article(meta: dict, page_data: dict, index: CardIndex) -> tuple[dict, list[dict]]:
    """Parse one Riot Rules FAQ & Clarifications article into its document record and structured rulings."""
    title, published, blades = _page_meta(page_data)
    doc: dict = {
        "id": meta["id"],
        "title": title or meta["id"],
        "publishedAt": published or "2025-10-16",
        "url": meta["url"],
        "language": meta["language"],
    }
    if meta.get("set"):
        doc["set"] = meta["set"]

    rulings: list[dict] = []

    # 1. Accordion-based FAQs (Origins FAQ)
    accordions = [b for b in blades if b.get("type") == "articleRichTextAccordion"]
    if accordions:
        for acc in accordions:
            header = acc.get("header") or {}
            section = (header.get("subtitle") or header.get("title") or "").strip() or None
            for grp in acc.get("groups", []):
                q = _strip_tags_inline(grp.get("label") or "")
                a = _clean_html_block((grp.get("content") or {}).get("body") or "")
                if q and a:
                    rulings.append(_make_ruling(doc, len(rulings) + 1, section, q, a, index))
        return doc, rulings

    # 2. Rich-text FAQs (Spiritforged, Unleashed, Vendetta, Radiance)
    body = "\n".join(_rich_bodies(blades))
    # For Unleashed FAQ, skip the essay-style prose before <h1>Frequently Asked Questions</h1>
    faq_start = re.search(r"<h1[^>]*>[^<]*Frequently Asked Questions[^<]*</h1>", body, re.I)
    if faq_start:
        body = body[faq_start.start():]

    blocks = re.findall(r"<(h[1-6]|p|ul|ol)[^>]*>(.*?)</\1>|(<hr\s*/?>)", body, re.S | re.I)
    section: str | None = None
    cur_q: str | None = None
    cur_a: list[str] = []

    def _flush() -> None:
        nonlocal cur_q, cur_a
        if cur_q and cur_a:
            rulings.append(_make_ruling(doc, len(rulings) + 1, section, cur_q, "\n".join(cur_a), index))
        cur_q = None
        cur_a = []

    for tag, inner, hr in blocks:
        if hr:
            _flush()
            continue
        tag = tag.lower()
        text = _clean_html_block(inner)
        if not text:
            continue
        if text.strip() in ("—", "-", "▲"):
            _flush()
            continue

        if tag in ("h1", "h2", "h3", "h4"):
            _flush()
            section = _strip_tags_inline(inner)
            continue

        if tag == "p":
            if _is_bold_italic_header(inner) and "?" not in text and not text.startswith(("Q:", "Q.")):
                _flush()
                section = _strip_tags_inline(inner)
                continue
            is_q = (
                text.startswith(("Q:", "Q."))
                or (_is_bold_paragraph(inner) and ("?" in text or text.startswith(("Q:", "Q."))))
            )
            if is_q:
                _flush()
                cur_q = _strip_tags_inline(inner)
                continue

        if cur_q:
            cur_a.append(text)

    _flush()
    return doc, rulings


def build_rules_data(files: dict[str, dict], cache_dir: Path = CACHE_DIR, refresh: bool = False,
                     today: str | None = None) -> tuple[dict, dict, dict]:
    """Fetch/parse all official Riot rules, errata, and FAQ documents and return ``(rules, errata, rulings)``."""
    fetched_through = today or datetime.datetime.now(datetime.UTC).date().isoformat()
    index = CardIndex(files)

    hub_en = fetch_next_data(RULES_HUB_EN, cache_dir / "rules-hub-en.json", refresh)
    hub_ko = fetch_next_data(RULES_HUB_KO, cache_dir / "rules-hub-ko.json", refresh)
    hub_docs = parse_rules_hub(hub_en, "en") + parse_rules_hub(hub_ko, "ko")

    errata_docs: list[dict] = []
    errata_entries: list[dict] = []
    for meta in ERRATA_SOURCES:
        page = fetch_next_data(meta["url"], cache_dir / f"{meta['id']}.json", refresh)
        doc, entries = parse_errata_article(meta, page, index)
        errata_docs.append(doc)
        errata_entries.extend(entries)

    faq_docs: list[dict] = []
    faq_rulings: list[dict] = []
    for meta in FAQ_SOURCES:
        page = fetch_next_data(meta["url"], cache_dir / f"{meta['id']}.json", refresh)
        doc, rulings = parse_faq_article(meta, page, index)
        faq_docs.append(doc)
        faq_rulings.extend(rulings)

    # Combine all official rules documents into rules.json
    all_docs = list(hub_docs)
    for d in errata_docs:
        entry = {"id": d["id"], "kind": "errata", "title": d["title"], "url": d["url"],
                 "language": d["language"], "updated": d.get("updated") or d["publishedAt"]}
        if d.get("set"):
            entry["set"] = d["set"]
        all_docs.append(entry)
    for d in faq_docs:
        entry = {"id": d["id"], "kind": "faq", "title": d["title"], "url": d["url"],
                 "language": d["language"], "updated": d["publishedAt"]}
        if d.get("set"):
            entry["set"] = d["set"]
        all_docs.append(entry)

    rules_doc = {
        "fetchedThrough": fetched_through,
        "source": RULES_HUB_EN,
        "coreRules": CORE_RULES,
        "symbols": keywords.KNOWN_SYMBOLS,
        "keywords": sorted(keywords.CANONICAL_KEYWORDS.values()),
        "documents": all_docs,
    }
    errata_doc = {
        "fetchedThrough": fetched_through,
        "source": RULES_HUB_EN,
        "documents": errata_docs,
        "entries": errata_entries,
    }
    rulings_doc = {
        "fetchedThrough": fetched_through,
        "source": RULES_INDEX_EN,
        "documents": faq_docs,
        "rulings": faq_rulings,
    }
    return rules_doc, errata_doc, rulings_doc


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="fetch rules, errata and FAQ pages again instead of reading .cache/rules")
    ap.add_argument("--cache", type=Path, default=CACHE_DIR)
    ap.add_argument("--date", help="override fetchedThrough ISO date (default: today UTC)")
    args = ap.parse_args()
    rules_doc, errata_doc, rulings_doc = build_rules_data(rbjson.load_cards(), args.cache, args.refresh, args.date)
    rbjson.dump(RULES_DIR / "rules.json", rules_doc)
    rbjson.dump(RULES_DIR / "errata.json", errata_doc)
    rbjson.dump(RULES_DIR / "rulings.json", rulings_doc)
    linked_errata = sum(1 for e in errata_doc["entries"] if "oracleId" in e)
    linked_rulings = sum(1 for r in rulings_doc["rulings"] if "oracleIds" in r)
    print(f"rules: {len(rules_doc['documents'])} documents, {len(rules_doc['symbols'])} symbols, {len(rules_doc['keywords'])} keywords")
    print(f"errata: {len(errata_doc['documents'])} documents, {len(errata_doc['entries'])} entries ({linked_errata} linked to oracleId)")
    print(f"rulings: {len(rulings_doc['documents'])} documents, {len(rulings_doc['rulings'])} rulings ({linked_rulings} linked to cards)")


if __name__ == "__main__":
    main()
