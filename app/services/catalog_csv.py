"""Bounded, validated catalog interchange. Each row represents a product and optional SKU."""

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Brand, Category, FragranceFamily, Product, ProductVariant
from app.services.audit import audit
from app.services.content import ContentError, safe_link
from app.services.inventory import change_stock

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 2000
REQUIRED = ("slug", "name", "brand_slug", "category_slug", "sku", "volume_ml", "price_som")
PRODUCT_OPTIONAL = {
    "description": 10000,
    "short_description": 500,
    "concentration": 40,
    "gender": 16,
    "season": 40,
    "occasion": 40,
    "status": 16,
    "meta_title": 180,
    "meta_description": 320,
    "canonical_url": 512,
}
FIELDS = (
    *REQUIRED,
    "stock",
    "compare_at_price_som",
    "low_stock_threshold",
    "variant_active",
    "family_slug",
    "intensity",
    "is_featured",
    *PRODUCT_OPTIONAL,
)
MODES = {"create", "update"}


class CsvError(ValueError):
    pass


@dataclass
class Row:
    number: int
    raw: dict
    product: dict = field(default_factory=dict)
    variant: dict = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    previous: dict = field(default_factory=dict)


@dataclass
class Preview:
    rows: list[Row]
    fingerprint: str

    @property
    def valid(self) -> bool:
        return bool(self.rows) and all(not row.errors for row in self.rows)


def _safe_cell(value):
    if isinstance(value, str) and (
        value.startswith(("\t", "\r", "\n"))
        or value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))
    ):
        return "'" + value
    return value


def _decode_cell(value: str) -> str:
    # Reverse the export escape, including escaped leading apostrophes.
    if value.startswith("'") and (value.startswith("''") or _safe_cell(value[1:]) != value[1:]):
        return value[1:]
    return value


def _money(value: str) -> int:
    if not re.fullmatch(r"[0-9]{1,12}(?:[.,][0-9]{1,2})?", value):
        raise CsvError("Цена: положительное число сомов, до двух знаков после запятой")
    result = int(Decimal(value.replace(",", ".")) * 100)
    if not 0 < result <= 2_000_000_000:
        raise CsvError("Цена должна быть положительной и не превышать 20 000 000 сомов")
    return result


def _integer(value: str, label: str, minimum=0, maximum=10_000_000) -> int:
    if not re.fullmatch(r"[0-9]{1,8}", value) or not minimum <= int(value) <= maximum:
        raise CsvError(f"{label}: целое число от {minimum} до {maximum}")
    return int(value)


def _boolean(value: str) -> bool:
    if value not in {"0", "1"}:
        raise CsvError("Логическое поле: только 0 или 1")
    return value == "1"


def _read(raw: bytes) -> list[Row]:
    if len(raw) > MAX_BYTES:
        raise CsvError("Файл превышает 2 МиБ")
    try:
        decoded = raw.decode("utf-8-sig")
        if "\x00" in decoded:
            raise CsvError("CSV содержит недопустимый нулевой символ")
        reader = csv.reader(io.StringIO(decoded, newline=""), strict=True)
        header = next(reader, [])
        if len(header) != len(set(header)) or not set(REQUIRED) <= set(header) <= set(FIELDS):
            raise CsvError("Неверные столбцы CSV. Используйте шаблон экспорта.")
        rows = []
        for values in reader:
            if not values:
                continue
            if len(rows) >= MAX_ROWS:
                raise CsvError(f"Не более {MAX_ROWS} строк за импорт")
            row = Row(reader.line_num, dict(zip(header, map(_decode_cell, values), strict=False)))
            if len(values) != len(header):
                row.errors.append("Количество значений не совпадает с заголовком")
            rows.append(row)
        if not rows:
            raise CsvError("Файл не содержит записей")
        return rows
    except (UnicodeDecodeError, csv.Error) as exc:
        raise CsvError("Некорректный CSV в кодировке UTF-8") from exc


def _lookup(db, model):
    return {item.slug: item for item in db.scalars(select(model))}


def _validate(row, mode, brands, categories, families, products, variants, volumes):
    raw = row.raw
    slug = raw["slug"].strip()
    name = raw["name"].strip()
    sku = raw["sku"].strip()
    if len(slug) > 180 or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise CsvError("Некорректный slug товара")
    if not 2 <= len(name) <= 200:
        raise CsvError("Название: от 2 до 200 символов")
    brand, category = brands.get(raw["brand_slug"]), categories.get(raw["category_slug"])
    if brand is None or category is None:
        raise CsvError("Бренд или категория не найдены")
    product = products.get(slug)
    if (mode == "create" and product is not None) or (mode == "update" and product is None):
        raise CsvError("Товар уже существует" if mode == "create" else "Товар не найден")
    row.product = {"slug": slug, "name": name, "brand_id": brand.id, "category_id": category.id}
    if mode == "create":
        row.product.update(status="draft", is_active=False)
    for key, limit in PRODUCT_OPTIONAL.items():
        if key in raw:
            value = raw[key]
            if len(value) > limit:
                raise CsvError(f"{key}: превышена допустимая длина")
            if key == "gender" and value not in {"female", "male", "unisex"}:
                raise CsvError("Недопустимый gender")
            if key == "status" and value not in {"draft", "published", "archived"}:
                raise CsvError("Недопустимый status")
            choices = {
                "concentration": {
                    "EDT",
                    "EDP",
                    "EDT Intense",
                    "EDP Intense",
                    "Parfum",
                    "Extrait",
                    "Cologne",
                    "Cologne Intense",
                },
                "season": {"all", "spring", "summer", "autumn", "winter"},
                "occasion": {"daily", "office", "evening", "special", "celebration"},
            }
            if key in choices and value not in choices[key]:
                raise CsvError(f"Недопустимое значение {key}")
            if key == "canonical_url" and value:
                try:
                    if not value.startswith("/") or safe_link(value) != value:
                        raise ContentError("Относительный адрес обязателен")
                except ContentError as exc:
                    raise CsvError(
                        "Canonical URL должен быть относительным адресом магазина"
                    ) from exc
            row.product[key] = (
                (value or None)
                if key in {"meta_title", "meta_description", "canonical_url"}
                else value
            )
    if "status" in row.product:
        row.product["is_active"] = row.product["status"] == "published"
    if "family_slug" in raw:
        family = families.get(raw["family_slug"])
        if raw["family_slug"] and family is None:
            raise CsvError("Семейство не найдено")
        row.product["family_id"] = family.id if family else None
    if "intensity" in raw:
        row.product["intensity"] = _integer(raw["intensity"], "Интенсивность", 1, 5)
    if "is_featured" in raw:
        row.product["is_featured"] = _boolean(raw["is_featured"])
    if product:
        row.previous["product"] = {key: getattr(product, key) for key in row.product}
        row.previous["product_id"] = product.id
    if not sku:
        if any(
            raw.get(key)
            for key in (
                "volume_ml",
                "price_som",
                "stock",
                "compare_at_price_som",
                "low_stock_threshold",
                "variant_active",
            )
        ):
            raise CsvError("Для данных варианта необходим SKU")
        return
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{1,63}", sku):
        raise CsvError("SKU: от 2 до 64 латинских заглавных букв, цифр, _ или -")
    variant = variants.get(sku)
    if mode == "create" and variant is not None:
        raise CsvError("SKU уже существует")
    if mode == "update" and (variant is None or variant.product_id != product.id):
        raise CsvError("SKU не принадлежит указанному товару")
    volume = _integer(raw["volume_ml"], "Объём", 1, 10000)
    other = volumes.get((product.id, volume)) if product else None
    if other is not None and other != sku:
        raise CsvError("Объём уже занят другим SKU")
    price = _money(raw["price_som"])
    row.variant = {"sku": sku, "volume_ml": volume, "price_tyiyn": price}
    if "compare_at_price_som" in raw:
        row.variant["compare_at_price_tyiyn"] = (
            _money(raw["compare_at_price_som"]) if raw["compare_at_price_som"] else None
        )
    compare = row.variant.get(
        "compare_at_price_tyiyn", variant.compare_at_price_tyiyn if variant else None
    )
    if compare is not None and compare <= price:
        raise CsvError("Старая цена должна быть строго выше текущей")
    if raw.get("stock"):
        row.variant["stock"] = _integer(raw["stock"], "Остаток")
    if raw.get("low_stock_threshold"):
        row.variant["low_stock_threshold"] = _integer(raw["low_stock_threshold"], "Порог остатка")
    if raw.get("variant_active"):
        row.variant["is_active"] = _boolean(raw["variant_active"])
    if variant:
        row.previous["variant_id"] = variant.id
        row.previous["variant"] = {key: getattr(variant, key) for key in row.variant}


def preview_import(db: Session, raw: bytes, mode: str) -> Preview:
    if mode not in MODES:
        raise CsvError("Неизвестный режим импорта")
    rows = _read(raw)
    brands, categories, families = (
        _lookup(db, model) for model in (Brand, Category, FragranceFamily)
    )
    products = _lookup(db, Product)
    variants = {variant.sku: variant for variant in db.scalars(select(ProductVariant))}
    volumes = {
        (variant.product_id, variant.volume_ml): variant.sku for variant in variants.values()
    }
    seen_products, seen_skus, seen_volumes = {}, set(), set()
    for row in rows:
        if row.errors:
            continue
        try:
            _validate(row, mode, brands, categories, families, products, variants, volumes)
            slug = row.product["slug"]
            if slug in seen_products and seen_products[slug] != row.product:
                raise CsvError("Строки одного товара содержат разные данные")
            seen_products[slug] = row.product
            if row.variant:
                sku, volume = row.variant["sku"], row.variant["volume_ml"]
                if sku in seen_skus or (slug, volume) in seen_volumes:
                    raise CsvError("Повторяющийся SKU или объём в файле")
                seen_skus.add(sku)
                seen_volumes.add((slug, volume))
        except CsvError as exc:
            row.errors.append(str(exc))
    # Check the combined changes for each product, including untouched SKU.
    grouped = {}
    for row in rows:
        if not row.errors:
            grouped.setdefault(row.product["slug"], []).append(row)
    for slug, group in grouped.items():
        product = products.get(slug)
        changes = group[0].product
        status = changes.get("status", product.status if product else "draft")
        if status != "published":
            continue
        if product is None:
            group[0].errors.append("Новый товар можно импортировать только как черновик или архив")
            continue
        active = {variant.sku: variant.is_active for variant in product.variants}
        for row in group:
            if "is_active" in row.variant:
                active[row.variant["sku"]] = row.variant["is_active"]
        description = changes.get("description", product.description)
        if not product.images or not description.strip() or not any(active.values()):
            group[0].errors.append(
                "Для опубликованного товара необходимы описание, фотография и активный SKU"
            )
    snapshot = json.dumps(
        [(r.product, r.variant, r.previous, r.errors) for r in rows],
        sort_keys=True,
        ensure_ascii=False,
    ).encode()
    fingerprint = hashlib.sha256(raw + mode.encode() + snapshot).hexdigest()
    return Preview(rows, fingerprint)


def apply_import(db: Session, raw: bytes, mode: str, *, actor_id: int, expected: str) -> int:
    """Revalidate under the SQLite writer lock and commit all changes together."""
    try:
        db.execute(text("BEGIN IMMEDIATE"))
        db.expire_all()
        preview = preview_import(db, raw, mode)
        if not preview.valid or preview.fingerprint != expected:
            raise CsvError("Данные изменились или содержат ошибки. Повторите предпросмотр.")
        products = {}
        for row in preview.rows:
            slug = row.product["slug"]
            if slug not in products:
                product = (
                    db.get(Product, row.previous["product_id"]) if mode == "update" else Product()
                )
                for key, value in row.product.items():
                    setattr(product, key, value)
                db.add(product)
                db.flush()
                products[slug] = product
            if row.variant:
                variant = (
                    db.get(ProductVariant, row.previous["variant_id"])
                    if mode == "update"
                    else ProductVariant(product_id=products[slug].id, stock=0)
                )
                for key, value in row.variant.items():
                    if key != "stock":
                        setattr(variant, key, value)
                db.add(variant)
                db.flush()
                if "stock" in row.variant:
                    change_stock(
                        db,
                        variant,
                        row.variant["stock"] - variant.stock,
                        movement_type="initial" if mode == "create" else "adjustment",
                        actor_id=actor_id,
                        reason="CSV импорт каталога",
                    )
        audit(
            db,
            actor_id=actor_id,
            action="catalog.csv." + mode,
            entity_type="catalog",
            entity_id=None,
            summary=f"Импорт CSV: {len(preview.rows)} строк",
        )
        db.commit()
        return len(preview.rows)
    except Exception:
        db.rollback()
        raise


def _som(value):
    return f"{value // 100}.{value % 100:02d}" if value is not None else ""


def export_catalog(db: Session) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=FIELDS)
    writer.writeheader()
    for product in db.scalars(select(Product).order_by(Product.id)):
        base = {key: getattr(product, key) or "" for key in PRODUCT_OPTIONAL}
        base.update(
            slug=product.slug,
            name=product.name,
            brand_slug=product.brand.slug,
            category_slug=product.category.slug,
            family_slug=product.family.slug if product.family else "",
            intensity=product.intensity,
            is_featured=int(product.is_featured),
        )
        for variant in product.variants or [None]:
            row = dict(base)
            if variant:
                row.update(
                    sku=variant.sku,
                    volume_ml=variant.volume_ml,
                    price_som=_som(variant.price_tyiyn),
                    compare_at_price_som=_som(variant.compare_at_price_tyiyn),
                    stock=variant.stock,
                    low_stock_threshold=variant.low_stock_threshold,
                    variant_active=int(variant.is_active),
                )
            writer.writerow(
                {
                    key: "'" + value
                    if isinstance(value, str) and value.startswith("'")
                    else _safe_cell(value)
                    for key, value in row.items()
                }
            )
    return output.getvalue().encode("utf-8-sig")
