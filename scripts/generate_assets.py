"""Build local perfume gallery WebP images from CC0 Met museum photographs.

Usage: uv run python -m scripts.generate_assets [--offline|--verify]
The source imagery is a historical visual illustration of fictional scents,
not an exact photo of commercially supplied goods. Original photos are
cached in data/tmp/met-sources so later builds run offline. New product
photos are staged under data/tmp/seed-products and registered by seed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from io import BytesIO
from pathlib import Path
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from scripts.seed import SCENTS

ROOT = Path(__file__).resolve().parents[1]
IMAGES = ROOT / "app/static/images"
SOURCES = ROOT / "data/tmp/met-sources"
PRODUCTS = ROOT / "data/tmp/seed-products"
LEGACY_SOURCES = IMAGES / "_sources"
LEGACY_PRODUCTS = IMAGES / "products"
CATEGORIES = IMAGES / "categories"
SHEETS = ROOT / "data/tmp/contact-sheets"
MANIFEST = IMAGES / "asset_sources.json"
TINTS = {
    "floral": (246, 218, 213),
    "amber": (222, 194, 162),
    "woody": (204, 192, 177),
    "fresh": (213, 235, 235),
    "citrus": (250, 232, 188),
    "gourmand": (227, 197, 184),
    "aromatic": (216, 227, 211),
    "musky": (228, 223, 222),
}
FAVICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<rect width="64" height="64" rx="7" fill="#191715"/>
<text x="28" y="45" font-family="Georgia,serif" font-size="50"
text-anchor="middle" fill="#F8F5EF">É</text>
<circle cx="52" cy="49" r="4.2" fill="#AA8961"/>
</svg>
"""


def scents() -> list[dict[str, str]]:
    items = []
    for line in SCENTS.splitlines():
        bits = line.strip().split("|")
        if len(bits) != 10:
            raise ValueError(f"Invalid SCENTS row: {line}")
        items.append({"slug": bits[1], "name": bits[2], "family": bits[4]})
    if len(items) != 52 or len({x["slug"] for x in items}) != 52:
        raise ValueError("Exactly 52 SCENTS expected")
    return items


def manifest() -> dict:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    products = data["products"]
    if len(products) != 52 or {p["slug"] for p in products} != {s["slug"] for s in scents()}:
        raise ValueError("Manifest products do not match 52 SCENTS")
    if len({p["object_id"] for p in products}) != 52:
        raise ValueError("Each product requires a distinct historic photograph")
    for entry in data["sources"].values():
        if entry["license"] != "CC0-1.0" or entry["museum"] != "The Metropolitan Museum of Art":
            raise ValueError("Unexpected license or collection")
    return data


def load_photo(data: dict, object_id: int, offline: bool) -> Image.Image:
    source_file = SOURCES / f"{object_id}.jpg"
    if not source_file.exists() and (LEGACY_SOURCES / source_file.name).is_file():
        source_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(LEGACY_SOURCES / source_file.name, source_file)
    if not source_file.exists():
        if offline:
            raise FileNotFoundError(source_file)
        url = data["sources"][str(object_id)]["image_url"]
        request = Request(url, headers={"User-Agent": "ElixirStoreAssets/1.0"})
        with urlopen(request, timeout=35) as response:
            body = response.read()
        Image.open(BytesIO(body)).verify()
        source_file.parent.mkdir(parents=True, exist_ok=True)
        source_file.write_bytes(body)
    photo = ImageOps.exif_transpose(Image.open(source_file)).convert("RGB")
    photo.load()
    if min(photo.size) < 180:
        raise ValueError(f"Insufficient photo resolution for {object_id}")
    return photo


def photo_fit(photo: Image.Image, size: tuple[int, int]) -> Image.Image:
    width, height = size
    if photo.width / photo.height >= width / height * 0.9:
        return ImageOps.fit(
            photo,
            size,
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.52),
        )
    background = ImageOps.fit(photo, size).filter(ImageFilter.GaussianBlur(36))
    foreground = ImageOps.contain(photo, (width - 52, height - 52))
    background.paste(
        foreground,
        ((width - foreground.width) // 2, (height - foreground.height) // 2),
    )
    return background


def photo_grade(photo: Image.Image, family: str = "musky") -> Image.Image:
    photo = ImageEnhance.Contrast(photo).enhance(1.045)
    photo = ImageEnhance.Color(photo).enhance(1.085)
    return Image.blend(photo, Image.new("RGB", photo.size, TINTS[family]), 0.047)


def save_webp(photo: Image.Image, path: Path, quality: int = 86) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as handle:
            photo.save(handle, format="WEBP", quality=quality, method=6)
    except FileExistsError:
        return


def render(data: dict, offline: bool) -> None:
    for index, entry in enumerate(data["products"]):
        target = PRODUCTS / f"{entry['slug']}.webp"
        if target.exists():
            continue
        legacy = LEGACY_PRODUCTS / target.name
        if legacy.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                with legacy.open("rb") as source, target.open("xb") as dest:
                    shutil.copyfileobj(source, dest)
            except FileExistsError:
                pass
            continue
        photo = load_photo(data, entry["object_id"], offline=offline)
        image = photo_fit(photo_grade(photo, entry["family"]), (780, 960))
        save_webp(image, target)
        print(f"PRODUCT {index + 1:02}/52 {entry['slug']}", flush=True)

    for name in ("hero-editorial.webp", "ritual.webp"):
        if (IMAGES / name).is_file():
            continue
        photo = load_photo(data, data["editorial"][name][0], offline=offline)
        save_webp(photo_fit(photo_grade(photo), (1280, 1460)), IMAGES / name, quality=88)
        print("EDITORIAL", name, flush=True)

    if not (IMAGES / "gift-editorial.webp").is_file():
        triptych = Image.new("RGB", (1560, 1360), (248, 245, 239))
        for index, object_id in enumerate(data["editorial"]["gift-editorial.webp"]):
            photo = load_photo(data, object_id, offline=offline)
            triptych.paste(photo_fit(photo_grade(photo), (520, 1360)), (index * 520, 0))
        save_webp(triptych, IMAGES / "gift-editorial.webp", quality=87)

    for category, object_id in data["categories"].items():
        if (CATEGORIES / f"{category}.webp").is_file():
            continue
        photo = load_photo(data, object_id, offline=offline)
        save_webp(
            photo_fit(photo_grade(photo), (940, 1040)),
            CATEGORIES / f"{category}.webp",
            quality=87,
        )
    if not (IMAGES / "favicon.svg").exists():
        (IMAGES / "favicon.svg").write_text(FAVICON, encoding="utf-8")
    attribution(data)
    contact_sheet(data)


def attribution(data: dict) -> None:
    lines = [
        "# Photographic image credits — ÉLIXIR educational demo",
        "",
        "The fragrance labels and all represented commercial products are fictional.",
        "These are **illustrative photographs of historic perfume bottles** and",
        "are not pictures of goods currently available for purchase.",
        "",
        "The source photos were designated Public Domain in The Met Collection API",
        "(isPublicDomain=true), published under the Metropolitan Museum's Open",
        "Access CC0 1.0 program. No attribution is legally required for CC0,",
        "but we include attribution voluntarily and identify each source.",
        "",
        "Open Access policy: https://www.metmuseum.org/hubs/open-access",
        "Rights: https://creativecommons.org/publicdomain/zero/1.0/",
        "",
        "Alterations: resizing, crops, light colour correction, backdrop extension",
        "and three-photo editorial montage. No original labels or logos added.",
        "The website loads only local copies of all imagery.",
        "",
        "| Local filename | Historic original | Collection source | License |",
        "|---|---|---|---|",
    ]
    rows = [(f"products/{x['slug']}.webp", x["object_id"]) for x in data["products"]]
    rows += [(name, i) for name, ids in data["editorial"].items() for i in ids]
    rows += [(f"categories/{name}.webp", i) for name, i in data["categories"].items()]
    for filename, object_id in rows:
        source = data["sources"][str(object_id)]
        name = source["title"].replace("|", "/")
        date = source["date"] or "date unknown"
        lines.append(
            f"| {filename} | {name} ({date}) "
            f"| [The Met object {object_id}]({source['object_url']}) | CC0 1.0 |"
        )
    lines += [
        "",
        "Historical artefacts are not associated with or endorsed by the fictional",
        "ÉLIXIR perfume brand or its fictional sub-brands.",
        "",
    ]
    (IMAGES / "ATTRIBUTION.md").write_text("\n".join(lines), encoding="utf-8")


def contact_sheet(data: dict) -> None:
    cols, thumb_w, thumb_h, gap = 8, 158, 222, 8
    rows = (len(data["products"]) + cols - 1) // cols
    canvas = Image.new(
        "RGB",
        (cols * (thumb_w + gap) + gap, rows * (thumb_h + gap) + gap),
        (248, 245, 239),
    )
    painter = ImageDraw.Draw(canvas)
    for index, entry in enumerate(data["products"]):
        image = Image.open(PRODUCTS / f"{entry['slug']}.webp").convert("RGB")
        thumb = ImageOps.fit(image, (thumb_w, thumb_h - 34))
        x = gap + index % cols * (thumb_w + gap)
        y = gap + index // cols * (thumb_h + gap)
        canvas.paste(thumb, (x, y))
        painter.text(
            (x + 3, y + thumb_h - 28),
            f"{index + 1:02} {entry['slug'][:18]}",
            fill=(25, 23, 21),
        )
    save_webp(canvas, SHEETS / "product-contact-sheet.webp", quality=82)


def verify(data: dict) -> None:
    images = [PRODUCTS / f"{p['slug']}.webp" for p in data["products"]]
    images += [IMAGES / x for x in data["editorial"]]
    images += [CATEGORIES / f"{name}.webp" for name in data["categories"]]
    seen = set()
    for path in images:
        if not path.is_file():
            raise FileNotFoundError(path)
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            if image.format != "WEBP" or min(image.size) < 650:
                raise ValueError(f"Invalid WebP or dimension for {path}")
        if path.parent == PRODUCTS:
            seen.add(hashlib.sha256(path.read_bytes()).hexdigest())
    if len(seen) != 52:
        raise ValueError(f"Expected 52 independent photos, got {len(seen)}")
    if not (IMAGES / "favicon.svg").exists():
        raise FileNotFoundError("favicon.svg")
    print(f"VERIFIED {len(images)} WebP images, 52 unique product files + favicon.svg")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--offline", action="store_true")
    options = parser.parse_args()
    data = manifest()
    if not options.verify:
        render(data, offline=options.offline)
    verify(data)


if __name__ == "__main__":
    main()
