"""Artwork identity clustering (illustrationId) for rbjson printings.

    uv run python tools/illustrations.py                 # summarize current clusters from mappings/illustrations.json
    uv run --with pillow python tools/illustrations.py --scan [--check-languages] [--write]

Every printing in rbjson carries an ``illustrationId`` (UUIDv5, persisted in ``data/uuids.json`` under
``illustrations``). Printings that depict the same illustration — across languages (en/ko/zh-cn), reprints,
stamped promos (OPP/PR/JDG), and unsigned/signed (*) showcase pairs — share one ``illustrationId``.

Offline builds and CI never require Pillow or network access: ``clusters()`` deterministically resolves clusters
from ``mappings/illustrations.json`` (verified same-art links and any split cross-language twins). Running
``--scan`` with Pillow downloads card images into ``.cache/art/`` (never committed), trims scanner margins,
crops the artwork frame (excluding borders, text boxes, stamps and signatures), computes a 128-bit horizontal +
vertical difference hash (HV-dHash) plus brightness-normalized 4x4 RGB distance (resilient to foil scan tint),
and discovers same-art pairs within every multi-printing oracle.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import hashlib
import json
import urllib.request
from pathlib import Path

import rbjson

MAPPING = rbjson.ROOT / "mappings" / "illustrations.json"
CACHE = rbjson.ROOT / ".cache" / "art"
PROMO_SETS = frozenset({"OPP", "PR", "JDG"})
# 128-bit HV-dHash + brightness-normalized RGB thresholds calibrated on all 893 multi-printing EN images:
# non-runes exhibit an empty valley at d in [36..43] (highest true same-art = 35, lowest distinct art = 44);
# runes share a central emblem so they use tighter thresholds to keep base/stamped runes separate from alt-arts.
MAX_DHASH_DIST = 38
MAX_COLOR_DIST = 32.0
RUNE_MAX_DHASH_DIST = 17
RUNE_MAX_COLOR_DIST = 22.0
WORKERS = 16


def load_mapping(path: Path = MAPPING) -> dict:
    """Load mappings/illustrations.json, or an empty mapping if absent."""
    if not path.exists():
        return {"sameArt": {}, "manualSameArt": {}, "splitLanguage": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {
        "sameArt": dict(data.get("sameArt", {})),
        "manualSameArt": dict(data.get("manualSameArt", {})),
        "splitLanguage": list(data.get("splitLanguage", [])),
    }


def save_mapping(mapping: dict, path: Path = MAPPING) -> None:
    """Write mappings/illustrations.json with sorted keys."""
    body: dict = {"sameArt": dict(sorted(mapping.get("sameArt", {}).items()))}
    if mapping.get("manualSameArt"):
        body["manualSameArt"] = dict(sorted(mapping["manualSameArt"].items()))
    body["splitLanguage"] = sorted(set(mapping.get("splitLanguage", [])))
    rbjson.dump(path, body)


def _secondary_sets() -> frozenset[str]:
    try:
        return frozenset(s["id"] for s in rbjson.load_sets() if s.get("type") in {"promo", "box"})
    except Exception:
        return frozenset({"OPP", "PR", "JDG"})


def _canon_key(printing: dict, secondary_sets: frozenset[str] | None = None) -> tuple:
    """Deterministic preference order for choosing a cluster's canonical representative printing id."""
    pid = printing["id"]
    set_code = pid.split("-", 1)[0]
    sec = _secondary_sets() if secondary_sets is None else secondary_sets
    return (
        rbjson.language(printing) != "en",
        printing.get("source") != "riot-gallery",
        set_code in sec,
        bool(printing.get("variant")),
        printing.get("suffix") == "*",
        bool(printing.get("suffix")),
        pid,
    )


def clusters(files: dict[str, dict], mapping: dict | None = None) -> dict[str, dict]:
    """Build ``{canon_id: {"id": canon_id, "printings": [...]}}`` deterministically from ``files`` and ``mapping``.

    1. Every English printing starts in its own singleton cluster, merged according to ``mapping["sameArt"]``
       and ``mapping["manualSameArt"]``.
    2. Every non-English printing joins its English twin (``pid.partition("~")[0]``) unless listed in
       ``mapping["splitLanguage"]``.
    3. Each connected component's key is its canonical representative printing id.
    """
    if mapping is None:
        mapping = load_mapping()
    split_lang: set[str] = set(mapping.get("splitLanguage", []))
    sec_sets = _secondary_sets()

    all_printings: dict[str, dict] = {
        p["id"]: p for body in files.values() for c in body["cards"] for p in c["printings"]
    }
    parent: dict[str, str] = {pid: pid for pid in all_printings}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    # 1. Explicit verified same-art links (e.g. signed *, stamped promos, reprints).
    # Union both tables separately so a manualSameArt entry on a shared key never drops a sameArt edge.
    for table in (mapping.get("sameArt", {}), mapping.get("manualSameArt", {})):
        for src, dst in table.items():
            if src in all_printings and dst in all_printings:
                union(src, dst)

    # 2. Cross-language twins share illustration unless explicitly split.
    for pid, p in all_printings.items():
        if rbjson.language(p) != "en" and pid not in split_lang:
            twin = pid.partition("~")[0]
            if twin in all_printings:
                union(pid, twin)

    groups: dict[str, list[dict]] = collections.defaultdict(list)
    for pid, p in all_printings.items():
        groups[find(pid)].append(p)

    out: dict[str, dict] = {}
    for members in groups.values():
        members.sort(key=lambda p: _canon_key(p, sec_sets))
        canon = members[0]["id"]
        out[canon] = {"id": canon, "printings": members}
    return dict(sorted(out.items()))


def _download(url: str, cache_dir: Path = CACHE) -> Path | None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    path = cache_dir / f"{key}.img"
    if path.exists() and path.stat().st_size > 0:
        return path
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "rbjson/0.8"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read()
        if data:
            path.write_bytes(data)
            return path
    except Exception:
        return None
    return None


def _trim_white_borders(im):
    """Trim uniform near-white padding bars (TCGplayer 1000x1000 square scans around portrait/landscape cards)."""
    from PIL import ImageChops

    rgb = im.convert("RGB")
    w, h = rgb.size
    corners = [rgb.getpixel((0, 0)), rgb.getpixel((w - 1, 0)), rgb.getpixel((0, h - 1)), rgb.getpixel((w - 1, h - 1))]
    if all(min(c) > 240 for c in corners):
        bg = rgb.copy()
        bg.paste((255, 255, 255), (0, 0, w, h))
        diff = ImageChops.difference(rgb, bg).convert("L")
        mask = diff.point(lambda x: 255 if x > 18 else 0)
        bbox = mask.getbbox()
        if bbox and (bbox[2] - bbox[0]) > w * 0.3 and (bbox[3] - bbox[1]) > h * 0.3:
            rgb = rgb.crop(bbox)
    return rgb


def _pixels(im) -> list:
    if hasattr(im, "get_flattened_data"):
        return list(im.get_flattened_data())
    return list(im.getdata())


def _hash_image(im, *, landscape: bool) -> tuple[int, tuple[float, ...]]:
    from PIL import Image

    w, h = im.size
    if landscape:
        box = (int(w * 0.12), int(h * 0.12), int(w * 0.88), int(h * 0.60))
    else:
        box = (int(w * 0.10), int(h * 0.12), int(w * 0.90), int(h * 0.54))
    art = im.crop(box)
    gray = art.convert("L")

    gh = _pixels(gray.resize((9, 8), Image.Resampling.LANCZOS))
    bits = 0
    for y in range(8):
        row = y * 9
        for x in range(8):
            bits = (bits << 1) | (1 if gh[row + x] < gh[row + x + 1] else 0)
    gv = _pixels(gray.resize((8, 9), Image.Resampling.LANCZOS))
    for y in range(8):
        for x in range(8):
            bits = (bits << 1) | (1 if gv[y * 8 + x] < gv[(y + 1) * 8 + x] else 0)

    # Mean-centered 4x4 RGB vector so global brightness/tint from foil scans cancels out
    small = _pixels(art.resize((4, 4), Image.Resampling.LANCZOS))
    channels = [[px[i] for px in small] for i in range(3)]
    norm = tuple(v - (sum(vals) / len(vals)) for vals in channels for v in vals)
    return bits, norm


def _art_fingerprints(path: Path, *, landscape: bool = False) -> list[tuple[int, tuple[float, ...]]] | None:
    """Compute 128-bit HV-dHash + mean-centered RGB fingerprints on the cropped artwork frame.

    Riot's CDN serves non-English Battlefields rotated 90 degrees (portrait canvas) while English Battlefields are
    landscape, so sideways landscape cards emit both +/-90 degree rotated fingerprints.
    """
    from PIL import Image

    try:
        with Image.open(path) as raw:
            im = _trim_white_borders(raw)
    except Exception:
        return None
    w, h = im.size
    is_land = landscape or (w > h * 1.15)
    if is_land and h > w:
        return [
            _hash_image(im.rotate(90, expand=True), landscape=True),
            _hash_image(im.rotate(-90, expand=True), landscape=True),
        ]
    return [_hash_image(im, landscape=is_land)]


def _dhash_dist(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def _color_dist(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    return (sum((x - y) ** 2 for x, y in zip(a, b, strict=True)) / len(a)) ** 0.5


def _min_dist(fps_a: list[tuple[int, tuple[float, ...]]], fps_b: list[tuple[int, tuple[float, ...]]]) -> tuple[int, float]:
    best = (128, 999.0)
    for ha, ca in fps_a:
        for hb, cb in fps_b:
            cand = (_dhash_dist(ha, hb), _color_dist(ca, cb))
            if cand < best:
                best = cand
    return best


def scan(files: dict[str, dict], *, check_languages: bool = False) -> dict:
    """Download and perceptually hash card artwork to discover same-art links across oracles (and optionally verify
    cross-language twins). Requires Pillow."""
    by_oracle: dict[str, list[tuple[dict, dict]]] = collections.defaultdict(list)
    for body in files.values():
        for card in body["cards"]:
            oid = card.get("oracleId") or rbjson.oracle_id(card)
            for p in card["printings"]:
                by_oracle[oid].append((card, p))

    url_orient: dict[str, bool] = {}
    en_multi: list[list[tuple[dict, dict]]] = []
    for items in by_oracle.values():
        en_items = [(c, p) for c, p in items if rbjson.language(p) == "en"]
        if len(en_items) > 1:
            en_multi.append(en_items)
            for c, p in en_items:
                if "image" in p:
                    url_orient[p["image"]] = c.get("orientation") == "landscape"

    lang_pairs: list[tuple[dict, dict, dict]] = []
    if check_languages:
        all_by_id = {p["id"]: (c, p) for b in files.values() for c in b["cards"] for p in c["printings"]}
        for pid, (c, p) in all_by_id.items():
            if rbjson.language(p) != "en" and "image" in p:
                twin_id = pid.partition("~")[0]
                if twin_id in all_by_id and "image" in all_by_id[twin_id][1]:
                    twin_p = all_by_id[twin_id][1]
                    lang_pairs.append((c, twin_p, p))
                    url_orient[p["image"]] = c.get("orientation") == "landscape"
                    url_orient[twin_p["image"]] = c.get("orientation") == "landscape"

    urls = sorted(url_orient)
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        paths = dict(zip(urls, pool.map(_download, urls), strict=True))

    fingerprints: dict[str, list[tuple[int, tuple[float, ...]]]] = {}
    for url, path in paths.items():
        if path is not None:
            fps = _art_fingerprints(path, landscape=url_orient[url])
            if fps is not None:
                fingerprints[url] = fps

    same_art: dict[str, str] = {}
    borderline: list[dict] = []
    matched_pairs: list[dict] = []

    for items in en_multi:
        imaged = [(c, p) for c, p in items if p.get("image") in fingerprints]
        if len(imaged) < 2:
            continue
        is_rune = imaged[0][0].get("type") == "rune"
        d_thresh = RUNE_MAX_DHASH_DIST if is_rune else MAX_DHASH_DIST
        c_thresh = RUNE_MAX_COLOR_DIST if is_rune else MAX_COLOR_DIST

        parent = {p["id"]: p["id"] for _, p in imaged}
        by_id = {p["id"]: p for _, p in imaged}

        def find(x: str, p: dict[str, str] = parent) -> str:
            while p[x] != x:
                p[x] = p[p[x]]
                x = p[x]
            return x

        for i in range(len(imaged)):
            _, pa = imaged[i]
            for j in range(i + 1, len(imaged)):
                _, pb = imaged[j]
                dd, cd = _min_dist(fingerprints[pa["image"]], fingerprints[pb["image"]])
                if dd <= d_thresh and cd <= c_thresh:
                    ra, rb = find(pa["id"]), find(pb["id"])
                    if ra != rb:
                        parent[rb] = ra
                    matched_pairs.append({"a": pa["id"], "b": pb["id"], "dhash": dd, "color": round(cd, 1)})
                elif dd <= d_thresh + 8 and cd <= c_thresh + 10:
                    borderline.append({"a": pa["id"], "b": pb["id"], "dhash": dd, "color": round(cd, 1)})

        comps: dict[str, list[dict]] = collections.defaultdict(list)
        for pid in parent:
            comps[find(pid)].append(by_id[pid])
        for members in comps.values():
            if len(members) > 1:
                members.sort(key=_canon_key)
                canon = members[0]["id"]
                for m in members[1:]:
                    same_art[m["id"]] = canon

    split_language: list[str] = []
    lang_outliers: list[dict] = []
    for _, twin_p, p in lang_pairs:
        fp_a = fingerprints.get(twin_p["image"])
        fp_b = fingerprints.get(p["image"])
        if fp_a and fp_b:
            dd, cd = _min_dist(fp_a, fp_b)
            if dd > MAX_DHASH_DIST or cd > MAX_COLOR_DIST:
                lang_outliers.append({"id": p["id"], "twin": twin_p["id"], "dhash": dd, "color": round(cd, 1)})
                if dd > MAX_DHASH_DIST + 8:
                    split_language.append(p["id"])

    return {
        "mapping": {"sameArt": dict(sorted(same_art.items())), "splitLanguage": sorted(split_language)},
        "downloaded": len(fingerprints),
        "total_urls": len(urls),
        "matched_pairs": matched_pairs,
        "borderline": sorted(borderline, key=lambda x: x["dhash"]),
        "lang_checked": len(lang_pairs),
        "lang_outliers": sorted(lang_outliers, key=lambda x: -x["dhash"]),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="store_true", help="download images into .cache/art and compute perceptual hashes (needs Pillow)")
    ap.add_argument("--check-languages", action="store_true", help="also compare every non-English printing against its English twin")
    ap.add_argument("--write", action="store_true", help="write discovered mappings to mappings/illustrations.json")
    args = ap.parse_args()
    files = rbjson.load_cards()
    if args.scan:
        result = scan(files, check_languages=args.check_languages)
        print(f"hashed {result['downloaded']}/{result['total_urls']} images; "
              f"sameArt links={len(result['mapping']['sameArt'])}, "
              f"borderline={len(result['borderline'])}, "
              f"lang_checked={result['lang_checked']}, lang_outliers={len(result['lang_outliers'])}")
        if result["borderline"]:
            print("Borderline pairs (inspect carefully):")
            for row in result["borderline"][:25]:
                print(" ", row)
        if result["lang_outliers"]:
            print("Cross-language outliers (inspect carefully):")
            for row in result["lang_outliers"][:25]:
                print(" ", row)
        if args.write:
            existing = load_mapping()
            mapping = {**result["mapping"], "manualSameArt": existing.get("manualSameArt", {})}
            save_mapping(mapping)
            print(f"wrote {MAPPING}")
    else:
        cl = clusters(files)
        total_p = sum(len(v["printings"]) for v in cl.values())
        en_cl = sum(1 for v in cl.values() if any(rbjson.language(p) == "en" for p in v["printings"]))
        multi = sum(1 for v in cl.values() if sum(1 for p in v["printings"] if rbjson.language(p) == "en") > 1)
        print(f"illustrations: {len(cl)} clusters across {total_p} printings ({en_cl} EN-backed, {multi} multi-EN-printing clusters)")


if __name__ == "__main__":
    main()
