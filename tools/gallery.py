"""Fetch Riot's card gallery, the one JSON document behind playriftbound.com/<locale>/card-gallery.

The page is a Next.js build: its HTML names a build id, and the gallery data lives at
/_next/data/<build id>/<locale>/card-gallery.json. The build id changes with every site deploy, so it is read
from the page on each fetch and never kept.
"""
from __future__ import annotations

import json
import re
import time
from collections.abc import Collection
from pathlib import Path

import net

SITE = "https://playriftbound.com"
# The gallery locale that serves each printing language.
LOCALE = {"en": "en-us", "fr": "fr-fr", "de": "de-de", "ja": "ja-jp", "ko": "ko-kr", "zh-cn": "zh-cn"}
LANGUAGE_OF_LOCALE = {locale: lang for lang, locale in LOCALE.items()}
# Riot gallery locales currently serving English card images; monitored for when localized printings launch.
MONITORED_LOCALES = ("fr-fr", "de-de", "es-es", "it-it", "ja-jp")
BLADE = "riftboundCardGallery"
BUILD_ID = re.compile(r'"buildId":"([^"]+)"')
NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.DOTALL)


def language(locale: str) -> str:
    """The rbjson printing language code for a gallery locale: ko-kr -> ko, zh-cn -> zh-cn."""
    return LANGUAGE_OF_LOCALE.get(locale, locale.split("-")[0])


def build_id(html: str) -> str:
    m = BUILD_ID.search(html)
    if not m:
        raise ValueError("the gallery page names no Next.js build id")
    return m.group(1)


def next_data(html: str) -> dict | None:
    """The page props embedded in ``__NEXT_DATA__`` of the gallery HTML, if present."""
    m = NEXT_DATA.search(html)
    if not m:
        return None
    props = json.loads(m.group(1)).get("props")
    if not isinstance(props, dict):
        return None
    try:
        blade(props)
    except (KeyError, TypeError, ValueError):
        return None
    return props


def data_url(build: str, locale: str) -> str:
    return f"{SITE}/_next/data/{build}/{locale}/card-gallery.json"


def blade(page: dict) -> dict:
    """The gallery blade of the page document: its sets and cards."""
    for b in page["pageProps"]["page"]["blades"]:
        if b.get("type") == BLADE:
            return b
    raise ValueError(f"the page has no {BLADE} blade")


READS = 3


def _fetch_complete(
    locale: str,
    expect_ids: Collection[str] | None = None,
    retries: int = 0,
    retry_delay: float = 20.0,
    sleep=time.sleep,
) -> dict:
    """Fetch ``locale`` and, when ``expect_ids`` names entries missing from a single Next.js ISR snapshot, wait for
    revalidation and union up to ``retries`` additional renders so transient CMS omissions do not leak into the cache."""
    page = _page(locale)
    if not expect_ids or retries <= 0:
        return page
    expected = set(expect_ids)
    for _ in range(retries):
        present = {e["id"] for e in cards(blade(page))}
        if expected <= present:
            break
        if retry_delay > 0:
            sleep(retry_delay)
        page = union_pages(page, _page(locale))
    return page


def fetch(
    locale: str = "en-us",
    cache: Path | None = None,
    refresh: bool = False,
    *,
    expect_ids: Collection[str] | None = None,
    retries: int = 0,
    retry_delay: float = 20.0,
    sleep=time.sleep,
) -> dict:
    """The gallery blade for a locale. With cache, the page document is kept at cache/gallery-<locale>.json and
    read from there on the next call, unless refresh asks for the live gallery again."""
    loader = (
        (lambda: _page(locale))
        if not expect_ids or retries <= 0
        else (lambda: _fetch_complete(locale, expect_ids, retries, retry_delay, sleep))
    )
    if cache:
        return blade(net.cached(cache / f"gallery-{locale}.json", refresh, loader))
    return blade(loader())


def _page(locale: str) -> dict:
    html = net.get(f"{SITE}/{locale}/card-gallery", timeout=120).decode("utf-8")
    url = data_url(build_id(html), locale)
    # Riot's gallery runs Next.js ISR behind Netlify Durable Cache and occasionally omits 1-2 random cards from a
    # single render (seen 2026-11-04 and 2026-12-21 on ko-kr). Because Netlify-Vary ignores arbitrary query params,
    # repeated _next/data reads within one ISR window can share an ETag. The HTML page's __NEXT_DATA__ has its own
    # cache key, so unioning it with the _next/data reads combines two independent renders with zero extra requests.
    pages = [json.loads(net.get(f"{url}?read={n}", timeout=120)) for n in range(READS)]
    embedded = next_data(html)
    if embedded is not None:
        pages.append(embedded)
    return union_pages(*pages)


def union_pages(first: dict, *others: dict) -> dict:
    """``first`` with duplicate entries removed and each card entry only a later page holds added in read order."""
    items = cards(blade(first))
    seen: set[str] = set()
    deduped: list[dict] = []
    for page_items in (items, *(cards(blade(other)) for other in others)):
        for e in page_items:
            if e["id"] not in seen:
                deduped.append(e)
                seen.add(e["id"])
    items[:] = deduped
    return first


def sets(gallery: dict) -> list[dict]:
    return gallery["sets"]["items"]


def cards(gallery: dict) -> list[dict]:
    return gallery["cards"]["items"]
