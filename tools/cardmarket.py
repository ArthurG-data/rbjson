"""Cardmarket's Riftbound product catalogue (game 22), cached under .cache/cardmarket."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import net

CATALOGUE = "https://downloads.s3.cardmarket.com/productCatalog/productList"
GAME = 22


@dataclass(frozen=True)
class Product:
    product_id: int
    expansion_id: int
    name: str
    metacard_id: int | None = None
    category_name: str = ""
    date_added: str = ""


def _get(url: str, cache: Path, refresh: bool) -> dict:
    return net.cached(cache / url.rsplit("/", 1)[1], refresh, lambda: net.get_json(url))


def _parse(rows: list[dict]) -> list[Product]:
    return [
        Product(
            r["idProduct"],
            r["idExpansion"],
            r["name"],
            r.get("idMetacard"),
            r.get("categoryName", ""),
            r.get("dateAdded", ""),
        )
        for r in rows
    ]


def singles(cache: Path, refresh: bool = False) -> list[Product]:
    """Every single card Cardmarket lists for Riftbound. The file has no collector number."""
    return _parse(_get(f"{CATALOGUE}/products_singles_{GAME}.json", cache, refresh)["products"])


def nonsingles(cache: Path, refresh: bool = False) -> list[Product]:
    """Every sealed/non-single product Cardmarket lists for Riftbound (boxes, boosters, decks, cases)."""
    return _parse(_get(f"{CATALOGUE}/products_nonsingles_{GAME}.json", cache, refresh)["products"])
