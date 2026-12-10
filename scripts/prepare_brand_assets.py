"""Prepare the supplied brand artwork locally; no database or media writes.

Run with uv run python -m scripts.prepare_brand_assets [--verify].
SVG input requires the system rsvg-convert executable.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageOps

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / ".assets"
OUTPUT = ROOT / "data/tmp/brand-assets"
LOGO_SIZE = (1200, 600)
COVER_SIZE = (1920, 1080)
IVORY = "#F8F5EF"

# (logo source, optional cover source, extraction modes)
# The supplied red Carolina Herrera lockup retains its colored background.
BRANDS = {
    "chanel": ("Chanel_logo_interlocking_cs.svg.webp", "chanel-banner.jpg", "alpha", "ink"),
    "dior": ("Dior_Logo.svg.webp", "dior-banner.jpg", "alpha", "light"),
    "yves-saint-laurent": (
        "Yves Saint Laurent logo.png",
        "Yves Saint Laurent banner.webp",
        "alpha",
        "ink",
    ),
    "giorgio-armani": ("Giorgio Armani logo.png", "giorgio-armani banner.svg", "alpha", "ink"),
    "tom-ford": ("Tom-Ford-logo.png", None, "alpha", None),
    "versace": ("Versace logo.png", "Versace banner.jpg", "alpha", "ink"),
    "jean-paul-gaultier": (
        "jean-paul-gaultier-logo.png",
        "jean-paul-gaultier-banner.png",
        "alpha",
        "ink",
    ),
    "carolina-herrera": (
        "Carolina Herrera logo.png",
        "t_carolina-herrera-new-york-icon3537.logowik.com.webp",
        "color",
        "circle",
    ),
    "rabanne": ("Rabanne.png", "Rabanne banner.jpg", "ink", "ink"),
    "maison-francis-kurkdjian": ("Maison_Francis_Kurkdjian.avif", None, "ink", None),
    "maison-margiela": ("Maison_Margiela_logo.svg.webp", None, "alpha", None),
    "jo-malone-london": ("JoMalone_Logo.jpg", None, "ink", None),
    "lattafa": ("LOGO-Lattafa.webp", None, "ink", None),
}

SVG_NS = "{http://www.w3.org/2000/svg}"
# Only static geometry is necessary for the supplied SVG. No scripts, images,
# styles, external resources, references, foreign objects, or entity declarations.
SVG_TAGS = {"svg", "g", "path", "rect", "circle", "ellipse", "polygon", "polyline", "line"}
SVG_ATTRS = {
    "width",
    "height",
    "viewBox",
    "preserveAspectRatio",
    "fill",
    "fill-rule",
    "clip-rule",
    "stroke",
    "stroke-width",
    "stroke-linecap",
    "stroke-linejoin",
    "opacity",
    "fill-opacity",
    "stroke-opacity",
    "transform",
    "d",
    "x",
    "y",
    "x1",
    "y1",
    "x2",
    "y2",
    "cx",
    "cy",
    "r",
    "rx",
    "ry",
    "points",
}


def rasterize_svg(path: Path) -> Image.Image:
    raw = path.read_bytes()
    if len(raw) > 1_000_000 or b"<!" in raw or b"<?" in raw:
        raise ValueError(f"Unsupported SVG declaration or size: {path}")
    root = ET.fromstring(raw)
    if root.tag != SVG_NS + "svg":
        raise ValueError(f"Invalid SVG root: {path}")
    for node in root.iter():
        if not node.tag.startswith(SVG_NS) or node.tag.removeprefix(SVG_NS) not in SVG_TAGS:
            raise ValueError(f"Unsupported SVG element: {node.tag}")
        for name, value in node.attrib.items():
            if name not in SVG_ATTRS or "url" in value.casefold():
                raise ValueError(f"Unsupported SVG attribute: {name}")
    result = subprocess.run(
        ["rsvg-convert", "--keep-aspect-ratio", "--width", "2400", "--height", "2400"],
        input=raw,
        capture_output=True,
        check=True,
        timeout=30,
    )
    with Image.open(io.BytesIO(result.stdout)) as image:
        return image.convert("RGBA")


def load_image(path: Path) -> Image.Image:
    if path.suffix.lower() == ".svg":
        return rasterize_svg(path)
    with Image.open(path) as image:
        if image.format not in {"PNG", "JPEG", "WEBP", "AVIF"}:
            raise ValueError(f"Unsupported image format: {path}")
        if image.width * image.height > 24_000_000 or getattr(image, "n_frames", 1) != 1:
            raise ValueError(f"Invalid source image: {path}")
        return ImageOps.exif_transpose(image).convert("RGBA")


def extract_mark(image: Image.Image, mode: str) -> Image.Image:
    """Recover logo ink from its matte; retain color for official red marks."""
    if mode == "color":
        mark = image.copy()
    elif mode == "circle":
        # The supplied red circular logo has white lettering. Fill enclosed
        # white regions, leaving the white outside the circle transparent.
        red, green, blue = image.convert("RGB").split()
        chroma = ImageChops.subtract(red, ImageChops.lighter(green, blue))
        alpha = chroma.point(lambda p: 255 if p > 50 else 0)
        padded = ImageOps.expand(alpha, border=1, fill=0)
        ImageDraw.floodfill(padded, (0, 0), 128)
        alpha = padded.crop((1, 1, image.width + 1, image.height + 1))
        alpha = alpha.point(lambda p: 0 if p == 128 else 255)
        mark = image.copy()
        mark.putalpha(alpha)
    else:
        if mode == "alpha":
            alpha = image.getchannel("A")
        elif mode == "ink":
            # Remove near-white paper and JPEG noise, including the gray
            # vignette in the supplied Maison Francis Kurkdjian artwork.
            alpha = ImageOps.grayscale(image).point(
                lambda p: max(0, min(255, round((220 - p) * 255 / 200)))
            )
        elif mode == "light":
            alpha = ImageOps.grayscale(image).point(
                lambda p: max(0, min(255, round((p - 55) * 255 / 195)))
            )
        else:
            raise ValueError(f"Unknown extraction mode: {mode}")
        mark = Image.new("RGBA", image.size, "#FFFFFF" if mode == "light" else "#191715")
        mark.putalpha(alpha)
    bounds = mark.getchannel("A").point(lambda p: 255 if p > 15 else 0).getbbox()
    if bounds is None:
        raise ValueError("No visible brand artwork")
    return mark.crop(bounds)


def centered(mark: Image.Image, size: tuple[int, int], *, cover: bool) -> Image.Image:
    width, height = size
    # Balance tall emblems against horizontal wordmarks without stretching.
    max_width = round(width * (0.68 if cover else 0.82))
    max_height = round(height * (0.56 if cover else 0.72))
    if mark.width / mark.height > 4:
        max_width = round(width * (0.72 if cover else 0.86))
    scale = min(max_width / mark.width, max_height / mark.height)
    scaled = mark.resize(
        (max(1, round(mark.width * scale)), max(1, round(mark.height * scale))),
        Image.Resampling.LANCZOS,
    )
    result = Image.new("RGBA", size, (0, 0, 0, 0))
    result.alpha_composite(scaled, ((width - scaled.width) // 2, (height - scaled.height) // 2))
    return result


def save(image: Image.Image, path: Path) -> None:
    image.save(path, format="WEBP", lossless=True, method=6)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def contact_sheet(kind: str) -> None:
    cols, card_w, card_h = 3, 400, 260
    rows = (len(BRANDS) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * card_w, rows * card_h), "#E8DFD2")
    draw = ImageDraw.Draw(sheet)
    for index, slug in enumerate(BRANDS):
        x, y = index % cols * card_w, index // cols * card_h
        with Image.open(OUTPUT / f"{slug}-{kind}.webp") as source:
            tile = ImageOps.contain(source.convert("RGBA"), (card_w - 20, card_h - 40))
        # Show transparency against the actual storefront palette.
        sheet.paste(IVORY, (x + 10, y + 10, x + card_w - 10, y + card_h - 30))
        sheet.paste(tile, (x + (card_w - tile.width) // 2, y + 10), tile)
        draw.text((x + 10, y + card_h - 25), slug, fill="#191715", font_size=15)
    save(sheet, OUTPUT / f"{kind}-contact-sheet.webp")


def build() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for slug, (logo_name, cover_name, logo_mode, cover_mode) in BRANDS.items():
        logo_source = SOURCE / logo_name
        logo = extract_mark(load_image(logo_source), logo_mode)
        logo_path = OUTPUT / f"{slug}-logo.webp"
        save(centered(logo, LOGO_SIZE, cover=False), logo_path)

        cover_mark = logo
        if cover_name is not None:
            cover_mark = extract_mark(load_image(SOURCE / cover_name), cover_mode)
        background = "#191715" if cover_mode == "light" else IVORY
        cover = Image.new("RGBA", COVER_SIZE, background)
        cover.alpha_composite(centered(cover_mark, COVER_SIZE, cover=True))
        cover_path = OUTPUT / f"{slug}-cover.webp"
        save(cover.convert("RGB"), cover_path)
        manifest[slug] = {
            "logo": {"source": logo_name, "sha256": digest(logo_path)},
            "cover": {
                "source": cover_name or logo_name,
                "fallback": cover_name is None,
                "sha256": digest(cover_path),
            },
        }
    (OUTPUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for kind in ("logo", "cover"):
        contact_sheet(kind)


def verify() -> None:
    manifest = json.loads((OUTPUT / "manifest.json").read_text(encoding="utf-8"))
    if set(manifest) != set(BRANDS):
        raise ValueError("Unexpected brand set")
    hashes = set()
    for slug in BRANDS:
        for kind, size in (("logo", LOGO_SIZE), ("cover", COVER_SIZE)):
            path = OUTPUT / f"{slug}-{kind}.webp"
            checksum = digest(path)
            if checksum != manifest[slug][kind]["sha256"] or checksum in hashes:
                raise ValueError(f"Invalid or duplicated file: {path}")
            hashes.add(checksum)
            if path.stat().st_size > 5_000_000:
                raise ValueError(f"Image exceeds media upload limit: {path}")
            with Image.open(path) as picture:
                if picture.format != "WEBP" or picture.size != size:
                    raise ValueError(f"Invalid WebP dimensions: {path}")
                if kind == "logo":
                    if picture.mode != "RGBA":
                        raise ValueError(f"Logo lacks transparency: {path}")
                    alpha = picture.getchannel("A")
                    bounds = alpha.getbbox()
                    if not bounds or alpha.getextrema() != (0, 255):
                        raise ValueError(f"Invalid logo alpha: {path}")
                    if not (
                        0 < bounds[0] < bounds[2] < size[0] and 0 < bounds[1] < bounds[3] < size[1]
                    ):
                        raise ValueError(f"Missing logo margins: {path}")
                elif picture.mode != "RGB":
                    raise ValueError(f"Cover is not opaque: {path}")
                picture.verify()
    for kind in ("logo", "cover"):
        with Image.open(OUTPUT / f"{kind}-contact-sheet.webp") as sheet:
            sheet.verify()
    print("Verified 13 transparent logos, 13 opaque covers and 2 contact sheets.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Verify existing staged artwork")
    args = parser.parse_args()
    if not args.verify:
        build()
    verify()


if __name__ == "__main__":
    main()
