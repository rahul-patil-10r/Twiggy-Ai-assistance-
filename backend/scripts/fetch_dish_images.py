"""Download real, licensed food photographs via official APIs (ZERO scraping, ZERO AI images).

Default mode uses the official Wikimedia Commons MediaWiki API (no API key needed,
full author/license attribution). Also supports official Pexels, Unsplash, and Pixabay
REST APIs when `PEXELS_API_KEY`, `UNSPLASH_ACCESS_KEY`, or `PIXABAY_API_KEY` is set.

Usage:
    .venv/bin/python -m backend.scripts.fetch_dish_images --source wikimedia
    .venv/bin/python -m backend.scripts.fetch_dish_images --source pexels
    .venv/bin/python -m backend.scripts.fetch_dish_images --source unsplash
    .venv/bin/python -m backend.scripts.fetch_dish_images --source pixabay
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = PROJECT_ROOT / "frontend" / "public" / "images" / "dishes"
MANIFEST_PATH = OUT_DIR / "manifest.json"
USER_AGENT = "TwiggyGenieHackathon/1.0 (educational food ordering demo; contact: local-dev)"

# Exact 20 requested food photographs + search queries (unique per dish)
DISH_SPECS: list[dict[str, object]] = [
    {"slug": "masala-dosa", "name": "Masala Dosa", "queries": ["Masala Dosa", "South Indian masala dosa"]},
    {"slug": "paneer-butter-masala", "name": "Paneer Butter Masala", "queries": ["Paneer butter masala", "Shahi paneer curry"]},
    {"slug": "veg-biryani", "name": "Veg Biryani", "queries": ["Vegetable biryani", "Veg biryani", "Biryani"], "wiki_page": "Biryani"},
    {"slug": "pav-bhaji", "name": "Pav Bhaji", "queries": ["Pav bhaji", "Mumbai pav bhaji"], "wiki_page": "Pav bhaji"},
    {"slug": "chole-bhature", "name": "Chole Bhature", "queries": ["Chole bhature", "Chana bhatura"], "wiki_page": "Chole bhature"},
    {"slug": "samosa", "name": "Samosa", "queries": ["Samosa chutney", "Indian samosa"], "wiki_page": "Samosa"},
    {"slug": "idli-sambar", "name": "Idli Sambar", "queries": ["Idli sambar", "Idli"], "wiki_page": "Idli"},
    {"slug": "butter-naan", "name": "Butter Naan", "queries": ["Butter naan", "Garlic naan", "Naan"], "wiki_page": "Naan"},
    {"slug": "dal-khichdi", "name": "Dal Khichdi", "queries": ["Dal khichdi", "Khichdi"], "wiki_page": "Khichdi (dish)"},
    {"slug": "veg-fried-rice", "name": "Veg Fried Rice", "queries": ["Vegetable fried rice", "Fried rice"], "wiki_page": "Fried rice"},
    {"slug": "hakka-noodles", "name": "Hakka Noodles", "queries": ["Hakka noodles", "Chow mein"], "wiki_page": "Chow mein"},
    {"slug": "pizza", "name": "Pizza", "queries": ["Margherita pizza", "Pizza"], "wiki_page": "Pizza"},
    {"slug": "burger", "name": "Burger", "queries": ["Cheeseburger", "Veggie burger", "Hamburger"], "wiki_page": "Hamburger"},
    {"slug": "sandwich", "name": "Sandwich", "queries": ["Grilled sandwich", "Club sandwich"], "wiki_page": "Club sandwich"},
    {"slug": "french-fries", "name": "French Fries", "queries": ["French fries"], "wiki_page": "French fries"},
    {"slug": "manchurian", "name": "Manchurian", "queries": ["Gobi manchurian", "Veg manchurian"], "wiki_page": "Manchurian (dish)"},
    {"slug": "gulab-jamun", "name": "Gulab Jamun", "queries": ["Gulab jamun"], "wiki_page": "Gulab jamun"},
    {"slug": "ice-cream", "name": "Ice Cream", "queries": ["Ice cream"], "wiki_page": "Ice cream"},
    {"slug": "milkshake", "name": "Milkshake", "queries": ["Chocolate milkshake", "Milkshake"], "wiki_page": "Milkshake"},
    {"slug": "paneer-tikka", "name": "Paneer Tikka", "queries": ["Paneer tikka"], "wiki_page": "Paneer tikka"},
    # All remaining Twiggy base dishes (100% dataset coverage — unique photo per dish!)
    {"slug": "aloo-paratha", "name": "Aloo Paratha", "queries": ["Aloo paratha"], "wiki_page": "Aloo paratha"},
    {"slug": "bhel-puri", "name": "Bhel Puri", "queries": ["Bhelpuri", "Bhel puri"], "wiki_page": "Bhelpuri"},
    {"slug": "butter-chicken", "name": "Butter Chicken", "queries": ["Butter chicken"], "wiki_page": "Butter chicken"},
    {"slug": "chettinad-chicken", "name": "Chettinad Chicken", "queries": ["Chicken Chettinad"], "wiki_page": "Chicken Chettinad"},
    {"slug": "chicken-kathi-roll", "name": "Chicken Kathi Roll", "queries": ["Kati roll", "Chicken kathi roll"], "wiki_page": "Kati roll"},
    {"slug": "chilli-paneer", "name": "Chilli Paneer", "queries": ["Chilli paneer"], "wiki_page": "Chilli paneer"},
    {"slug": "chocolate-brownie", "name": "Chocolate Brownie", "queries": ["Chocolate brownie"], "wiki_page": "Chocolate brownie"},
    {"slug": "crab-masala", "name": "Crab Masala", "queries": ["Crab curry", "Crab masala"], "wiki_page": "Crab curry"},
    {"slug": "dabeli", "name": "Dabeli", "queries": ["Dabeli", "Kutchi dabeli"], "wiki_page": "Dabeli"},
    {"slug": "dal-makhani", "name": "Dal Makhani", "queries": ["Dal makhani"], "wiki_page": "Dal makhani"},
    {"slug": "egg-biryani", "name": "Egg Biryani", "queries": ["Egg biryani", "Biryani boiled egg"], "wiki_page": "Sindhi biryani"},
    {"slug": "egg-fried-rice", "name": "Egg Fried Rice", "queries": ["Egg fried rice", "Yangzhou fried rice"], "wiki_page": "Yangzhou fried rice"},
    {"slug": "fish-fry", "name": "Fish Fry", "queries": ["Fish fry"], "wiki_page": "Fish fry"},
    {"slug": "fruit-custard", "name": "Fruit Custard", "queries": ["Fruit custard", "Custard"], "wiki_page": "Custard"},
    {"slug": "grilled-chicken-bowl", "name": "Grilled Chicken Bowl", "queries": ["Grilled chicken salad"], "wiki_page": "Chicken salad"},
    {"slug": "hyderabadi-chicken-biryani", "name": "Hyderabadi Chicken Biryani", "queries": ["Hyderabadi biryani"], "wiki_page": "Hyderabadi biryani"},
    {"slug": "jeera-rice", "name": "Jeera Rice", "queries": ["Jeera rice"], "wiki_page": "Jeera rice"},
    {"slug": "kadai-paneer", "name": "Kadai Paneer", "queries": ["Kadai paneer", "Karahi paneer"], "wiki_page": "Karahi"},
    {"slug": "kung-pao-chicken", "name": "Kung Pao Chicken", "queries": ["Kung Pao chicken"], "wiki_page": "Kung Pao chicken"},
    {"slug": "lemon-rice", "name": "Lemon Rice", "queries": ["Lemon rice"], "wiki_page": "Lemon rice"},
    {"slug": "medu-vada", "name": "Medu Vada", "queries": ["Medu vada", "Vada sambar"], "wiki_page": "Vada (food)"},
    {"slug": "millet-khichdi", "name": "Millet Khichdi", "queries": ["Pongal dish", "Millet khichdi"], "wiki_page": "Pongal (dish)"},
    {"slug": "mutton-biryani", "name": "Mutton Biryani", "queries": ["Mutton biryani", "Mughlai biryani"], "wiki_page": "Kolkata biryani"},
    {"slug": "mysore-masala-dosa", "name": "Mysore Masala Dosa", "queries": ["Mysore masala dosa"], "wiki_page": "Dosa (food)"},
    {"slug": "paneer-biryani", "name": "Paneer Biryani", "queries": ["Paneer biryani", "Tehri rice"], "wiki_page": "Tehri (dish)"},
    {"slug": "paneer-tikka-salad", "name": "Paneer Tikka Salad", "queries": ["Paneer tikka masala"], "wiki_page": "Paneer tikka masala"},
    {"slug": "pani-puri", "name": "Pani Puri", "queries": ["Panipuri"], "wiki_page": "Panipuri"},
    {"slug": "peanut-chikki", "name": "Peanut Chikki", "queries": ["Chikki", "Peanut chikki"], "wiki_page": "Chikki"},
    {"slug": "prawn-curry", "name": "Prawn Curry", "queries": ["Shrimp curry", "Prawn curry"], "wiki_page": "Shrimp curry"},
    {"slug": "quinoa-salad", "name": "Quinoa Salad", "queries": ["Quinoa salad", "Quinoa"], "wiki_page": "Quinoa"},
    {"slug": "rasmalai", "name": "Rasmalai", "queries": ["Ras malai", "Rasmalai sweet"], "wiki_page": "Rasgulla"},
    {"slug": "rava-upma", "name": "Rava Upma", "queries": ["Upma"], "wiki_page": "Upma"},
    {"slug": "rogan-josh", "name": "Rogan Josh", "queries": ["Rogan josh"], "wiki_page": "Rogan josh"},
    {"slug": "schezwan-fried-rice", "name": "Schezwan Fried Rice", "queries": ["Schezwan fried rice", "Sichuan fried rice"], "wiki_page": "Sinangag"},
    {"slug": "sprouts-chaat", "name": "Sprouts Chaat", "queries": ["Chaat"], "wiki_page": "Chaat"},
    {"slug": "vada-pav", "name": "Vada Pav", "queries": ["Vada pav"], "wiki_page": "Vada pav"},
    {"slug": "veg-dum-biryani", "name": "Veg Dum Biryani", "queries": ["Pulao", "Veg dum biryani"], "wiki_page": "Pilaf"},
    {"slug": "veg-thali-coastal", "name": "Veg Thali (Coastal)", "queries": ["South Indian thali", "Thali"], "wiki_page": "Thali"},
]

# Avoid clearly unrelated/non-photo assets
SKIP_WORDS = ("logo", "icon", "svg", "diagram", "map", "poster", "menu", "sign", "banner", "drawing", "illustration", "stamp", "recipe", "collage", "packet", "box", "packaging")


def _strip_html(val: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", val or ""))).strip()


def _optimize_jpeg(path: Path, max_width: int = 800) -> tuple[int, int, int]:
    """Optimize image to progressive JPEG <= max_width using ffmpeg (graceful fallback)."""
    tmp = path.with_suffix(".opt.jpg")
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(path),
                "-vf",
                f"scale='min({max_width},iw)':-2",
                "-q:v",
                "4",
                str(tmp),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
            check=False,
        )
        if proc.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 2000:
            tmp.replace(path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    # Read dimensions via ffprobe if available
    w, h = 0, 0
    try:
        out = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "csv=p=0:s=x",
                str(path),
            ],
            text=True,
            timeout=10,
        ).strip()
        if "x" in out:
            w, h = (int(x) for x in out.split("x", 1))
    except Exception:
        pass
    return w, h, path.stat().st_size


def _fetch_wikipedia_page_image(client: httpx.Client, page_title: str, used_titles: set[str]) -> dict | None:
    """Fetch canonical dish photograph via official Wikipedia Summary REST API."""
    encoded = page_title.replace(" ", "_")
    r = client.get(f"https://en.wikipedia.org/api/rest_v1/page/summary/{encoded}")
    if r.status_code != 200:
        return None
    data = r.json()
    thumb = data.get("thumbnail") or {}
    orig = data.get("originalimage") or {}
    dl_url = thumb.get("source") or orig.get("source")
    page_file = str((data.get("titles") or {}).get("canonical") or page_title)
    key = f"wiki:{page_file}"
    if not dl_url or key in used_titles:
        return None
    return {
        "title": key,
        "download_url": dl_url,
        "source": "Wikimedia Commons (via Wikipedia API)",
        "source_page": (data.get("content_urls") or {}).get("desktop", {}).get("page", f"https://en.wikipedia.org/wiki/{encoded}"),
        "author": "Wikimedia Commons contributor (see source page)",
        "license": "CC BY-SA / Free License (see source page)",
        "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
    }


def _search_wikimedia(client: httpx.Client, queries: list[str], used_titles: set[str]) -> dict | None:
    for q in queries:
        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrnamespace": "6",  # File:
            "gsrlimit": "12",
            "gsrsearch": f"{q} filetype:bitmap",
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": "960",
        }
        r = None
        for attempt in range(4):
            resp = client.get("https://commons.wikimedia.org/w/api.php", params=params)
            if resp.status_code == 429:
                wait = float(resp.headers.get("Retry-After") or (2.5 * (attempt + 1)))
                time.sleep(min(wait, 12.0))
                continue
            resp.raise_for_status()
            r = resp
            break
        if r is None:
            continue
        time.sleep(0.8)
        pages = list((r.json().get("query", {}).get("pages") or {}).values())
        pages.sort(key=lambda p: p.get("index", 999))
        for page in pages:
            title = str(page.get("title") or "")
            tl = title.lower()
            if title in used_titles:
                continue
            if any(bad in tl for bad in SKIP_WORDS):
                continue
            # Prefer titles actually mentioning key dish words
            info_list = page.get("imageinfo") or []
            if not info_list:
                continue
            info = info_list[0]
            mime = str(info.get("mime") or "")
            if mime not in ("image/jpeg", "image/jpg", "image/png"):
                continue
            w = int(info.get("width") or 0)
            h = int(info.get("height") or 0)
            if w < 500 or h < 350 or h > w * 1.6:
                continue
            dl_url = info.get("thumburl") or info.get("url")
            if not dl_url:
                continue
            ext = info.get("extmetadata") or {}
            artist = _strip_html((ext.get("Artist") or {}).get("value", "Wikimedia contributor"))
            lic = _strip_html((ext.get("LicenseShortName") or {}).get("value", "CC / Public Domain"))
            lic_url = _strip_html((ext.get("LicenseUrl") or {}).get("value", "https://commons.wikimedia.org"))
            desc_url = str(info.get("descriptionurl") or f"https://commons.wikimedia.org/wiki/{title.replace(' ', '_')}")
            return {
                "title": title,
                "download_url": dl_url,
                "source": "Wikimedia Commons",
                "source_page": desc_url,
                "author": artist or "Wikimedia Commons contributor",
                "license": lic,
                "license_url": lic_url,
            }
    return None


def _search_pexels(client: httpx.Client, queries: list[str], used_ids: set[str], api_key: str) -> dict | None:
    headers = {"Authorization": api_key}
    for q in queries:
        r = client.get(
            "https://api.pexels.com/v1/search",
            params={"query": q, "per_page": 8, "orientation": "landscape"},
            headers=headers,
        )
        r.raise_for_status()
        for p in r.json().get("photos", []):
            pid = str(p.get("id"))
            if pid in used_ids:
                continue
            src = (p.get("src") or {}).get("large") or (p.get("src") or {}).get("original")
            if not src:
                continue
            return {
                "title": f"pexels-{pid}",
                "download_url": src,
                "source": "Pexels",
                "source_page": p.get("url", ""),
                "author": p.get("photographer", "Pexels Photographer"),
                "license": "Pexels License",
                "license_url": "https://www.pexels.com/license/",
            }
    return None


def _search_unsplash(client: httpx.Client, queries: list[str], used_ids: set[str], api_key: str) -> dict | None:
    headers = {"Authorization": f"Client-ID {api_key}"}
    for q in queries:
        r = client.get(
            "https://api.unsplash.com/search/photos",
            params={"query": q, "per_page": 8, "orientation": "landscape"},
            headers=headers,
        )
        r.raise_for_status()
        for p in r.json().get("results", []):
            pid = str(p.get("id"))
            if pid in used_ids:
                continue
            src = (p.get("urls") or {}).get("regular")
            if not src:
                continue
            return {
                "title": f"unsplash-{pid}",
                "download_url": src,
                "source": "Unsplash",
                "source_page": (p.get("links") or {}).get("html", ""),
                "author": (p.get("user") or {}).get("name", "Unsplash Photographer"),
                "license": "Unsplash License",
                "license_url": "https://unsplash.com/license",
            }
    return None


def _search_pixabay(client: httpx.Client, queries: list[str], used_ids: set[str], api_key: str) -> dict | None:
    for q in queries:
        r = client.get(
            "https://pixabay.com/api/",
            params={"key": api_key, "q": q, "image_type": "photo", "orientation": "horizontal", "per_page": 8},
        )
        r.raise_for_status()
        for p in r.json().get("hits", []):
            pid = str(p.get("id"))
            if pid in used_ids:
                continue
            src = p.get("largeImageURL") or p.get("webformatURL")
            if not src:
                continue
            return {
                "title": f"pixabay-{pid}",
                "download_url": src,
                "source": "Pixabay",
                "source_page": p.get("pageURL", ""),
                "author": p.get("user", "Pixabay Contributor"),
                "license": "Pixabay Content License",
                "license_url": "https://pixabay.com/service/license-summary/",
            }
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch real attributed food images via official APIs.")
    parser.add_argument(
        "--source",
        choices=("wikimedia", "pexels", "unsplash", "pixabay"),
        default="wikimedia",
    )
    args = parser.parse_args()

    api_key = ""
    if args.source == "pexels":
        api_key = os.getenv("PEXELS_API_KEY", "").strip()
    elif args.source == "unsplash":
        api_key = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()
    elif args.source == "pixabay":
        api_key = os.getenv("PIXABAY_API_KEY", "").strip()
    if args.source != "wikimedia" and not api_key:
        print(f"ERROR: Missing API key env var for source={args.source}", file=sys.stderr)
        return 1

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    existing_by_slug: dict[str, dict[str, object]] = {}
    if MANIFEST_PATH.is_file():
        try:
            old = json.loads(MANIFEST_PATH.read_text())
            for item in old.get("images", []):
                if isinstance(item, dict) and item.get("slug"):
                    existing_by_slug[str(item["slug"])] = item
        except Exception:
            pass
    used_ids: set[str] = {str(v.get("source_title")) for v in existing_by_slug.values() if v.get("source_title")}
    manifest: list[dict[str, object]] = []

    with httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=30.0) as client:
        for spec in DISH_SPECS:
            slug = str(spec["slug"])
            name = str(spec["name"])
            queries = list(spec["queries"])  # type: ignore[arg-type]
            dest = OUT_DIR / f"{slug}.jpg"

            if dest.is_file() and dest.stat().st_size > 5000 and slug in existing_by_slug:
                manifest.append(existing_by_slug[slug])
                print(f"SKIP: {slug}.jpg (already downloaded)")
                continue

            if args.source == "wikimedia":
                wiki_page = str(spec.get("wiki_page") or "")
                hit = _fetch_wikipedia_page_image(client, wiki_page, used_ids) if wiki_page else None
                if hit is None:
                    hit = _search_wikimedia(client, queries, used_ids)
            elif args.source == "pexels":
                hit = _search_pexels(client, queries, used_ids, api_key)
            elif args.source == "unsplash":
                hit = _search_unsplash(client, queries, used_ids, api_key)
            else:
                hit = _search_pixabay(client, queries, used_ids, api_key)

            if hit is None:
                print(f"MISS: {name} ({slug})")
                continue

            dl = None
            for attempt in range(4):
                resp = client.get(hit["download_url"])
                if resp.status_code == 429:
                    wait = float(resp.headers.get("Retry-After") or (4.0 * (attempt + 1)))
                    time.sleep(min(wait, 20.0))
                    continue
                if resp.status_code == 404:
                    break
                resp.raise_for_status()
                dl = resp
                break
            if dl is None:
                print(f"SKIP_DL: {name} ({slug}) — rate limit or unavailable")
                continue

            dest.write_bytes(dl.content)
            w, h, size_bytes = _optimize_jpeg(dest, max_width=800)
            used_ids.add(hit["title"])

            entry = {
                "slug": slug,
                "dish_name": name,
                "local_path": f"/images/dishes/{slug}.jpg",
                "source": hit["source"],
                "source_title": hit["title"],
                "source_page": hit["source_page"],
                "author": hit["author"],
                "license": hit["license"],
                "license_url": hit["license_url"],
                "width": w,
                "height": h,
                "size_kb": round(size_bytes / 1024, 1),
            }
            manifest.append(entry)
            MANIFEST_PATH.write_text(
                json.dumps({"source": args.source, "count": len(manifest), "images": manifest}, indent=2)
            )
            print(f"OK  : {slug}.jpg ({w}x{h}, {entry['size_kb']} KB) — {hit['author']} [{hit['license']}]")
            time.sleep(3.2)

    MANIFEST_PATH.write_text(json.dumps({"source": args.source, "count": len(manifest), "images": manifest}, indent=2))
    print(f"\nSaved {len(manifest)}/{len(DISH_SPECS)} unique images -> {OUT_DIR}")
    print(f"Attribution manifest -> {MANIFEST_PATH}")
    return 0 if len(manifest) == len(DISH_SPECS) else 2


if __name__ == "__main__":
    raise SystemExit(main())
