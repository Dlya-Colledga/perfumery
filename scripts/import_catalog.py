"""Import the curated real-perfume catalog into the configured ÉLIXIR database.

Run from the repository root after Alembic migration:

    uv run --env-file .env python -m scripts.import_catalog --dry-run
    uv run --env-file .env python -m scripts.import_catalog --apply

The command uses the same DATABASE_URL/MEDIA_ROOT as the running application.
It snapshots the database and registered media before applying changes.
Existing admin-managed descriptions, prices, stocks and product photos are
preserved; --force-fields refreshes editorial fields only.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from sqlalchemy import func, select, text

from app.core.database import SessionLocal
from app.models import (
    Brand,
    Category,
    Collection,
    CollectionProduct,
    FragranceFamily,
    FragranceNote,
    MediaAsset,
    Product,
    ProductImage,
    ProductNote,
    ProductVariant,
    SiteSetting,
)
from app.services.backups import create_backup
from app.services.content import save_collection
from app.services.inventory import change_stock
from app.services.media import get_url, safe_path, upload
from app.services.products import apply_product_form, validate_publication

PROJECT = Path(__file__).resolve().parents[1]
CATALOG = PROJECT / "data/catalog"
BRAND_IMAGES = PROJECT / "data/tmp/brand-assets"
MOCK_ORIGINAL = "Без названия326_20261208225424.png"
BRANDS = (
    "dior",
    "chanel",
    "yves-saint-laurent",
    "giorgio-armani",
    "versace",
    "rabanne",
    "jean-paul-gaultier",
    "carolina-herrera",
    "tom-ford",
    "maison-margiela",
    "jo-malone-london",
    "maison-francis-kurkdjian",
    "lattafa",
)
LEGACY_BRANDS = {
    "elune",
    "aube",
    "velours",
    "aurum",
    "lumiere",
    "fleur-du-vent",
    "nuit-dor",
    "oris",
    "seve",
    "vespera",
    "arome",
    "loriente",
    "solis",
}
CATEGORIES = {
    "men": ("Для него", "Мужская парфюмерия: свежие, древесные и пряные композиции."),
    "women": ("Для неё", "Женская парфюмерия: от воздушных цветов до насыщенных амбровых нот."),
    "unisex": (
        "Унисекс",
        "Композиции, которые выбирают по характеру и нотам, без гендерных рамок.",
    ),
}
FAMILIES = {
    "floral": ("Цветочные", "Розы, жасмин, белые цветы и цветочные аккорды."),
    "woody": ("Древесные", "Сандал, кедр, ветивер и древесные оттенки."),
    "amber": ("Амбровые", "Тёплые смолы, ваниль и многогранные амбровые аккорды."),
    "citrus": ("Цитрусовые", "Бергамот, лимон, мандарин и искристые ноты."),
    "fresh": ("Свежие", "Лёгкие прохладные и чистые композиции."),
    "aromatic": ("Фужерные", "Лаванда, ароматные травы, древесные и пряные оттенки."),
    "chypre": ("Шипровые", "Контрастные мшистые, цветочные и древесные сочетания."),
    "gourmand": ("Гурманские", "Кофе, ваниль, шоколад и кондитерские нюансы."),
    "leather": ("Кожаные", "Кожа, дымные и древесные оттенки."),
    "musky": ("Мускусные", "Прозрачные и тёплые мускусные композиции."),
    "fruity": ("Фруктовые", "Свежие и сочные фруктовые аккорды."),
    "aquatic": ("Акватические", "Водные, морские и прохладные оттенки."),
    "spicy": ("Пряные", "Кардамон, перец, корица и другие специи."),
}
CONCENTRATIONS = {
    "EDT",
    "EDP",
    "EDT Intense",
    "EDP Intense",
    "Parfum",
    "Extrait",
    "Cologne",
    "Cologne Intense",
}
SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
NOTE_PATTERN = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$")


class CatalogError(ValueError):
    """Invalid import data, configuration or conflicting existing identity."""


def _read_array(root: Path, filename: str) -> list[dict]:
    path = root / filename
    if not path.is_file():
        raise CatalogError(f"Отсутствует файл набора данных: {path}")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, list) or not all(isinstance(x, dict) for x in value):
        raise CatalogError(f"Ожидался массив объектов: {filename}")
    return value


def load_catalog(root: Path = CATALOG) -> dict[str, list[dict]]:
    data = {
        "brands": _read_array(root, "brands.json"),
        "products": _read_array(root, "products.json"),
        "variants": _read_array(root, "variants.json"),
        "notes": _read_array(root, "notes.json"),
        "collections": _read_array(root, "collections.json"),
        "sources": _read_array(root, "sources.json"),
    }
    errors: list[str] = []
    brand_slugs = [x.get("slug") for x in data["brands"]]
    product_slugs = [x.get("slug") for x in data["products"]]
    variant_skus = [x.get("sku") for x in data["variants"]]
    if len(brand_slugs) != 13 or set(brand_slugs) != set(BRANDS):
        errors.append("Требуются ровно 13 указанных брендов со стабильными slug")
    if len(product_slugs) != 52 or len(set(product_slugs)) != 52:
        errors.append("Требуются ровно 52 товара с уникальными slug")
    if not data["variants"] or len(variant_skus) != len(set(variant_skus)):
        errors.append("SKU должны быть уникальными")
    if not data["collections"]:
        errors.append("Отсутствуют коллекции")
    for brand in data["brands"]:
        if not all(
            brand.get(k)
            for k in ("name", "slug", "country", "description", "meta_title", "meta_description")
        ):
            errors.append(f"Не заполнены поля бренда: {brand.get('slug')}")
        if not SLUG_PATTERN.fullmatch(str(brand.get("slug", ""))):
            errors.append(f"Неверный slug бренда: {brand.get('slug')}")
    for product in data["products"]:
        slug = product.get("slug")
        if not SLUG_PATTERN.fullmatch(str(slug or "")):
            errors.append(f"Неверный slug аромата: {slug}")
        if product.get("brand_slug") not in set(BRANDS):
            errors.append(f"Неизвестный бренд для {slug}")
        if product.get("category_slug") not in CATEGORIES:
            errors.append(f"Неизвестная категория для {slug}")
        if product.get("family_slug") not in FAMILIES:
            errors.append(f"Неизвестное семейство для {slug}")
        if product.get("concentration") not in CONCENTRATIONS:
            errors.append(f"Неподдерживаемая концентрация: {slug}")
        if product.get("gender") not in {"male", "female", "unisex"}:
            errors.append(f"Неверный пол: {slug}")
        if product.get("season") not in {"all", "spring", "summer", "autumn", "winter"}:
            errors.append(f"Неверный сезон: {slug}")
        if product.get("occasion") not in {"daily", "office", "evening", "special", "celebration"}:
            errors.append(f"Неверное назначение: {slug}")
        if not isinstance(product.get("intensity"), int) or not 1 <= product["intensity"] <= 5:
            errors.append(f"Неверная интенсивность: {slug}")
        if not all(
            str(product.get(k, "")).strip()
            for k in ("name", "description", "short_description", "meta_title", "meta_description")
        ):
            errors.append(f"Не заполнены описания/SEO: {slug}")
    volumes: dict[str, set[int]] = {}
    variant_prices: dict[str, list[tuple[int, int]]] = {}
    for row in data["variants"]:
        slug = row.get("product_slug")
        volume = row.get("volume_ml")
        price = row.get("price_tyiyn")
        previous = row.get("compare_at_price_tyiyn")
        if slug not in product_slugs or not isinstance(volume, int) or not 1 <= volume <= 500:
            errors.append(f"Некорректный SKU или объём: {row.get('sku')}")
            continue
        if volume in volumes.setdefault(slug, set()):
            errors.append(f"Объём повторён в аромате {slug}: {volume}")
        volumes[slug].add(volume)
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{1,63}", str(row.get("sku", ""))):
            errors.append(f"Некорректный SKU: {row.get('sku')}")
        if not isinstance(price, int) or not 0 < price <= 2_000_000_000:
            errors.append(f"Недопустимая цена SKU: {row.get('sku')}")
        else:
            variant_prices.setdefault(slug, []).append((volume, price))
        if previous is not None and (not isinstance(previous, int) or previous <= price):
            errors.append(f"Старая цена не выше текущей: {row.get('sku')}")
        for key in ("stock", "low_stock_threshold"):
            if not isinstance(row.get(key), int) or not 0 <= row[key] <= 1_000_000:
                errors.append(f"Недопустимый {key} для {row.get('sku')}")
    if set(volumes) != set(product_slugs):
        errors.append("У каждого из 52 ароматов должен быть минимум один SKU")
    for slug, values in variant_prices.items():
        ordered = sorted(values)
        if any(
            current[1] >= following[1]
            for current, following in zip(ordered, ordered[1:], strict=False)
        ):
            errors.append(f"Цена не увеличивается вместе с объёмом: {slug}")
    note_targets: set[str] = set()
    note_names: dict[str, str] = {}
    note_links: set[tuple[str, str, str]] = set()
    for row in data["notes"]:
        slug = row.get("slug")
        if row.get("product_slug") not in product_slugs or row.get("phase") not in {
            "top",
            "heart",
            "base",
        }:
            errors.append(f"Неверная связь ноты: {row}")
        if not NOTE_PATTERN.fullmatch(str(slug or "")) or not str(row.get("name", "")).strip():
            errors.append(f"Некорректная нота: {row}")
        if slug in note_names and note_names[slug] != row.get("name"):
            errors.append(f"Разные названия у ноты {slug}")
        link = (row.get("product_slug"), row.get("phase"), slug)
        if link in note_links:
            errors.append(f"Повторная связь ноты {link}")
        note_links.add(link)
        note_names[slug] = row.get("name")
        note_targets.add(row.get("product_slug"))
    if note_targets != set(product_slugs):
        errors.append("У каждого аромата должна быть минимум одна проверенная нота")
    for row in data["collections"]:
        if not SLUG_PATTERN.fullmatch(str(row.get("slug", ""))):
            errors.append(f"Неверный slug коллекции {row.get('slug')}")
        if not row.get("name") or not row.get("product_slugs"):
            errors.append(f"Пустая коллекция {row.get('slug')}")
        if set(row.get("product_slugs", [])) - set(product_slugs):
            errors.append(f"Коллекция {row.get('slug')} ссылается на несуществующий аромат")
    source_slugs = [row.get("product_slug") for row in data["sources"]]
    if len(source_slugs) != 52 or set(source_slugs) != set(product_slugs):
        errors.append("Источники должны иметь привязку ко всем 52 ароматам")
    for row in data["sources"]:
        if (
            not isinstance(row.get("urls"), list)
            or not row["urls"]
            or not all(isinstance(url, str) and url.startswith("https://") for url in row["urls"])
        ):
            errors.append(f"Некорректные URL источников: {row.get('product_slug')}")
    if errors:
        raise CatalogError("\n".join(dict.fromkeys(errors)))
    return data


def _lookup(db, model, slug: str):
    return db.scalar(select(model).where(model.slug == slug))


def _ref_data(db) -> tuple[dict, dict]:
    categories = {}
    for index, (slug, (name, description)) in enumerate(CATEGORIES.items()):
        category = _lookup(db, Category, slug)
        if category is None:
            category = db.scalar(select(Category).where(Category.name == name))
        if category is None:
            category = Category(
                slug=slug,
                name=name,
                description=description,
                status="published",
                sort_order=index * 10,
                meta_title=f"{name} — купить парфюмерию в Кыргызстане | ÉLIXIR",
                meta_description=f"{description} Выберите аромат и объём в каталоге ÉLIXIR.",
            )
            db.add(category)
        categories[slug] = category
    families = {}
    for slug, (name, description) in FAMILIES.items():
        family = _lookup(db, FragranceFamily, slug)
        if family is None:
            family = db.scalar(select(FragranceFamily).where(FragranceFamily.name == name))
        if family is None:
            family = FragranceFamily(slug=slug, name=name, description=description)
            db.add(family)
        families[slug] = family
    db.flush()
    return categories, families


def _brand_media(db, brand: Brand, row: dict, assets: Path, result: Counter) -> None:
    first_registration = db.get(SiteSetting, "catalog.brand_images_initialized") is None
    for suffix, field in (("logo", "logo_media_id"), ("cover", "media_asset_id")):
        path = assets / f"{row['slug']}-{suffix}.webp"
        if not path.is_file():
            result[f"missing_{suffix}"] += 1
            continue
        if getattr(brand, field) is not None and not first_registration:
            result[f"existing_{suffix}_preserved"] += 1
            continue
        asset = upload(
            db,
            path.read_bytes(),
            path.name,
            asset_type="brands",
            alt_text=f"{'Логотип' if suffix == 'logo' else 'Обложка бренда'} {row['name']}",
        )
        if getattr(brand, field) != asset.id:
            setattr(brand, field, asset.id)
            result[f"linked_{suffix}"] += 1
        if suffix == "logo":
            brand.logo_path = get_url(asset)


def _brand_rows(db, rows: list[dict], assets: Path, result: Counter, force: bool) -> dict:
    output = {}
    for index, row in enumerate(rows):
        slug = row["slug"]
        brand = _lookup(db, Brand, slug)
        if brand is None:
            brand = Brand(slug=slug, name=row["name"])
            db.add(brand)
            fresh = True
            result["brands_created"] += 1
        else:
            fresh = False
            result["brands_reused"] += 1
        for field, value in (
            ("name", row["name"]),
            ("country", row["country"]),
            ("description", row["description"]),
            ("meta_title", row["meta_title"]),
            ("meta_description", row["meta_description"]),
            ("sort_order", row.get("sort_order", index * 10)),
        ):
            if fresh or force or getattr(brand, field, None) in (None, ""):
                setattr(brand, field, value)
        if fresh:
            brand.status = "published"
        db.flush()
        _brand_media(db, brand, row, assets, result)
        output[slug] = brand
    return output


def _image(db, product: Product, mock: MediaAsset | None, result: Counter) -> None:
    if product.images:
        result["existing_product_images_preserved"] += 1
        return
    if mock is None:
        result["products_without_placeholder"] += 1
        return
    db.add(
        ProductImage(
            product_id=product.id,
            path=get_url(mock),
            media_asset_id=mock.id,
            alt_text=f"Временная иллюстрация аромата {product.brand.name} {product.name}",
            sort_order=0,
            is_primary=True,
        )
    )
    result["product_images_linked"] += 1


def _product_rows(db, rows, brands, categories, families, mock, result, force):
    products = {}
    publish_candidates = set()
    for row in rows:
        product = _lookup(db, Product, row["slug"])
        fresh = product is None
        if fresh:
            product = Product()
        elif product.status == "draft" and not product.images:
            # A previous import can have left an incomplete draft when the
            # required user-supplied placeholder had not been registered.
            publish_candidates.add(row["slug"])
        if fresh or force:
            form = dict(row)
            form.update(
                brand_id=brands[row["brand_slug"]].id,
                category_id=categories[row["category_slug"]].id,
                family_id=families[row["family_slug"]].id,
                status="draft" if fresh else row.get("status", "published"),
                is_featured="on" if row.get("is_featured") else "",
            )
            apply_product_form(db, product, form)
        if fresh:
            db.add(product)
            db.flush()
            result["products_created"] += 1
            publish_candidates.add(row["slug"])
        else:
            result["products_reused"] += 1
        products[row["slug"]] = product
        _image(db, product, mock, result)
    db.flush()
    return products, publish_candidates


def _variant_rows(db, rows, products, result):
    for row in rows:
        product = products[row["product_slug"]]
        variant = db.scalar(select(ProductVariant).where(ProductVariant.sku == row["sku"]))
        if variant is not None:
            if variant.product_id != product.id or variant.volume_ml != row["volume_ml"]:
                raise CatalogError(f"Артикул {row['sku']} уже принадлежит другому объёму/товару")
            result["variants_preserved"] += 1
            continue
        conflict = db.scalar(
            select(ProductVariant).where(
                ProductVariant.product_id == product.id,
                ProductVariant.volume_ml == row["volume_ml"],
            )
        )
        if conflict:
            result["variants_preserved"] += 1
            continue
        variant = ProductVariant(
            product_id=product.id,
            sku=row["sku"],
            volume_ml=row["volume_ml"],
            price_tyiyn=row["price_tyiyn"],
            compare_at_price_tyiyn=row.get("compare_at_price_tyiyn"),
            stock=0,
            low_stock_threshold=row["low_stock_threshold"],
            is_active=bool(row.get("is_active", True)),
        )
        db.add(variant)
        db.flush()
        change_stock(
            db,
            variant,
            row["stock"],
            movement_type="initial",
            reason="Первичное заполнение ассортимента ÉLIXIR",
        )
        result["variants_created"] += 1
    db.flush()


def _note_rows(db, rows, products, result):
    notes = {}
    for row in rows:
        slug = row["slug"]
        note = notes.get(slug) or _lookup(db, FragranceNote, slug)
        if note is None:
            note = db.scalar(select(FragranceNote).where(FragranceNote.name == row["name"]))
        if note is None:
            note = FragranceNote(slug=slug, name=row["name"])
            db.add(note)
            db.flush()
            result["notes_created"] += 1
        notes[slug] = note
        product = products[row["product_slug"]]
        existing = db.get(ProductNote, (product.id, note.id, row["phase"]))
        if existing is None:
            db.add(
                ProductNote(
                    product_id=product.id,
                    note_id=note.id,
                    phase=row["phase"],
                    sort_order=int(row.get("sort_order", 0)),
                )
            )
            result["pyramid_links_created"] += 1
    db.flush()


def _publish_new(db, rows, products, publish_candidates, result):
    for row in rows:
        if row["slug"] not in publish_candidates:
            continue
        product = products[row["slug"]]
        if product.status != "draft":
            continue
        # Drafts created by the importer have all variants and references now.
        db.expire(product, ["variants", "images"])
        try:
            validate_publication(product, db)
        except ValueError:
            result["drafts_not_ready"] += 1
            continue
        product.status = "published"
        product.is_active = True
        result["products_published"] += 1


def _collection_rows(db, rows, products, result):
    for index, row in enumerate(rows):
        coll = _lookup(db, Collection, row["slug"])
        if coll is None:
            coll = Collection()
            save_collection(
                db,
                coll,
                {
                    "name": row["name"],
                    "slug": row["slug"],
                    "description": row.get("description", ""),
                    "status": "published",
                    "sort_order": row.get("sort_order", index * 10),
                },
            )
            db.flush()
            result["collections_created"] += 1
        else:
            result["collections_preserved"] += 1
        existing_ids = {link.product_id for link in coll.products}
        for order, slug in enumerate(row["product_slugs"]):
            product = products[slug]
            if product.id not in existing_ids:
                db.add(
                    CollectionProduct(
                        collection_id=coll.id, product_id=product.id, sort_order=order
                    )
                )
                existing_ids.add(product.id)
                result["collection_links_created"] += 1
    db.flush()
    offers = _lookup(db, Collection, "discounted")
    if offers is None:
        offers = next(
            (
                collection
                for collection in db.scalars(select(Collection))
                if "скидк" in collection.name.casefold()
            ),
            None,
        )
    if offers:
        key = db.get(SiteSetting, "home.offers_collection")
        if key is None:
            db.add(
                SiteSetting(key="home.offers_collection", value=str(offers.id), value_type="string")
            )
            result["offers_collection_set"] += 1


def _archive_fictional(db, result):
    old_brands = db.scalars(select(Brand).where(Brand.slug.in_(LEGACY_BRANDS))).all()
    for brand in old_brands:
        for product in db.scalars(select(Product).where(Product.brand_id == brand.id)).all():
            if product.status != "archived":
                product.status = "archived"
                product.is_active = False
                result["fictional_products_archived"] += 1
        if brand.status != "archived":
            brand.status = "archived"
            result["fictional_brands_archived"] += 1
    db.flush()


def _mock_asset(db, diagnostics=None):
    matches = db.scalars(select(MediaAsset).where(MediaAsset.original_name == MOCK_ORIGINAL)).all()
    if len(matches) > 1:
        raise CatalogError("Найдено несколько media_assets с исходным именем мокового файла")
    if not matches:
        return None
    asset = matches[0]
    if not safe_path(asset.storage_key).is_file():
        if diagnostics is not None:
            diagnostics["placeholder_error"] = (
                f"Моковое медиа №{asset.id}: отсутствует {asset.storage_key}"
            )
        return None
    return asset


def dry_run(data, assets=BRAND_IMAGES) -> dict:
    with SessionLocal() as db:
        diagnostics = {}
        mock = _mock_asset(db, diagnostics)
        result = {
            "operation": "dry-run",
            "brands_in_data": len(data["brands"]),
            "products_in_data": len(data["products"]),
            "variants_in_data": len(data["variants"]),
            "notes_in_data": len(data["notes"]),
            "collections_in_data": len(data["collections"]),
            "brands_existing": db.scalar(
                select(func.count()).select_from(Brand).where(Brand.slug.in_(BRANDS))
            ),
            "products_existing": db.scalar(
                select(func.count())
                .select_from(Product)
                .where(Product.slug.in_([row["slug"] for row in data["products"]]))
            ),
            "placeholder_id": mock.id if mock else None,
            "missing_brand_assets": [
                f"{row['slug']}-{suffix}.webp"
                for row in data["brands"]
                for suffix in ("logo", "cover")
                if not (assets / f"{row['slug']}-{suffix}.webp").is_file()
            ],
        }
        result.update(diagnostics)
        return result


def import_catalog(data, *, assets=BRAND_IMAGES, force_fields=False) -> dict:
    """One transaction; callers of this function provide their own backup."""
    result = Counter()
    with SessionLocal() as db:
        try:
            if db.bind.dialect.name == "sqlite":
                db.execute(text("BEGIN IMMEDIATE"))
            mock = _mock_asset(db, result)
            result["placeholder_id"] = mock.id if mock is not None else 0
            categories, families = _ref_data(db)
            brands = _brand_rows(db, data["brands"], assets, result, force_fields)
            products, publish_candidates = _product_rows(
                db, data["products"], brands, categories, families, mock, result, force_fields
            )
            _variant_rows(db, data["variants"], products, result)
            _note_rows(db, data["notes"], products, result)
            _publish_new(db, data["products"], products, publish_candidates, result)
            _collection_rows(db, data["collections"], products, result)
            _archive_fictional(db, result)
            if db.get(SiteSetting, "catalog.brand_images_initialized") is None:
                db.add(
                    SiteSetting(
                        key="catalog.brand_images_initialized",
                        value="1",
                        value_type="string",
                    )
                )
            db.commit()
        except Exception:
            db.rollback()
            raise
    return dict(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--dry-run", action="store_true", help="Проверить данные без изменений")
    action.add_argument("--apply", action="store_true", help="Сделать backup и импорт")
    parser.add_argument(
        "--force-fields",
        action="store_true",
        help="Принудительно обновить редакционные поля товаров/брендов; цены и остатки сохраняются",
    )
    parser.add_argument("--catalog-dir", type=Path, default=CATALOG)
    parser.add_argument("--brand-assets", type=Path, default=BRAND_IMAGES)
    args = parser.parse_args()
    data = load_catalog(args.catalog_dir)
    preview = dry_run(data, args.brand_assets)
    print(json.dumps(preview, ensure_ascii=False, indent=2))
    if args.dry_run:
        return
    backup = create_backup()
    print("Backup API:", json.dumps(backup, ensure_ascii=False))
    outcome = import_catalog(data, assets=args.brand_assets, force_fields=args.force_fields)
    print("Импорт:", json.dumps(outcome, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
