"""Catalog editor rules shared by admin endpoints.

All stored amounts are integer tyiyn, while editor input is decimal KGS.
"""

import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Brand, Category, FragranceFamily, Product, ProductVariant, StockMovement
from app.services.content import ContentError, safe_link


class ProductError(ValueError):
    def __init__(self, field: str, message: str):
        self.field = field
        super().__init__(message)


_CYRILLIC = str.maketrans(
    {
        "а": "a",
        "б": "b",
        "в": "v",
        "г": "g",
        "д": "d",
        "е": "e",
        "ё": "e",
        "ж": "zh",
        "з": "z",
        "и": "i",
        "й": "i",
        "к": "k",
        "л": "l",
        "м": "m",
        "н": "n",
        "о": "o",
        "п": "p",
        "р": "r",
        "с": "s",
        "т": "t",
        "у": "u",
        "ф": "f",
        "х": "h",
        "ц": "ts",
        "ч": "ch",
        "ш": "sh",
        "щ": "sch",
        "ъ": "",
        "ы": "y",
        "ь": "",
        "э": "e",
        "ю": "yu",
        "я": "ya",
    }
)


def slugify(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", str(value).strip().casefold())
    normalized = normalized.translate(_CYRILLIC)
    normalized = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")[:180]


def parse_som(value: str, *, field: str = "price_som", optional: bool = False) -> int | None:
    text = str(value or "").strip().replace(" ", "").replace(",", ".")
    if not text and optional:
        return None
    try:
        amount = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise ProductError(field, "Введите сумму в сомах, например 1250,50") from exc
    if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -2:
        raise ProductError(field, "Цена должна быть положительной с точностью до тыйына")
    result = int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if result > 2_000_000_000:
        raise ProductError(field, "Слишком большая сумма")
    return result


def validate_publication(product: Product, db: Session) -> None:
    if not product.name.strip():
        raise ProductError("name", "Укажите название")
    if not product.description.strip():
        raise ProductError("description", "Для публикации нужно описание")
    brand = db.get(Brand, product.brand_id)
    if not brand or brand.status != "published":
        raise ProductError("brand_id", "Для публикации выберите опубликованный бренд")
    category = db.get(Category, product.category_id)
    if not category or category.status != "published":
        raise ProductError("category_id", "Для публикации выберите опубликованную категорию")
    if not any(variant.is_active for variant in product.variants):
        raise ProductError("variants", "Добавьте хотя бы один активный SKU")
    if not product.images:
        raise ProductError("images", "Добавьте фотографию товара")


def apply_product_form(db: Session, product: Product, form) -> None:
    """Strict allowlist, with validation before the caller commits."""
    name = str(form.get("name", "")).strip()
    if not 2 <= len(name) <= 200:
        raise ProductError("name", "Название: от 2 до 200 символов")
    slug = slugify(str(form.get("slug", "")).strip() or name)
    if not slug:
        raise ProductError("slug", "Не удалось сформировать адрес страницы")
    if db.scalar(select(Product.id).where(Product.slug == slug, Product.id != (product.id or -1))):
        raise ProductError("slug", "Такой адрес страницы уже используется")
    try:
        brand_id = int(str(form.get("brand_id", "")))
        category_id = int(str(form.get("category_id", "")))
    except ValueError as exc:
        raise ProductError("brand_id", "Выберите бренд и категорию") from exc
    if not db.get(Brand, brand_id):
        raise ProductError("brand_id", "Выберите существующий бренд")
    if not db.get(Category, category_id):
        raise ProductError("category_id", "Выберите существующую категорию")
    family_str = str(form.get("family_id", "")).strip()
    try:
        family_id = int(family_str) if family_str else None
    except ValueError as exc:
        raise ProductError("family_id", "Некорректное семейство") from exc
    if family_id and not db.get(FragranceFamily, family_id):
        raise ProductError("family_id", "Выберите существующее семейство")
    gender = str(form.get("gender", "unisex"))
    concentration = str(form.get("concentration", "EDP"))
    season = str(form.get("season", "all"))
    occasion = str(form.get("occasion", "daily"))
    status = str(form.get("status", "draft"))
    if gender not in {"female", "male", "unisex"}:
        raise ProductError("gender", "Неверная категория")
    if concentration not in {
        "EDT",
        "EDP",
        "EDT Intense",
        "EDP Intense",
        "Parfum",
        "Extrait",
        "Cologne",
        "Cologne Intense",
    }:
        raise ProductError("concentration", "Выберите концентрацию")
    if season not in {"all", "spring", "summer", "autumn", "winter"}:
        raise ProductError("season", "Выберите сезон")
    if occasion not in {"daily", "office", "evening", "special", "celebration"}:
        raise ProductError("occasion", "Выберите назначение")
    if status not in {"draft", "published", "archived"}:
        raise ProductError("status", "Недопустимый статус")
    try:
        intensity = int(str(form.get("intensity", "3")))
    except ValueError as exc:
        raise ProductError("intensity", "Интенсивность должна быть числом") from exc
    if not 1 <= intensity <= 5:
        raise ProductError("intensity", "Интенсивность: от 1 до 5")
    canonical = str(form.get("canonical_url", "")).strip()
    if canonical and not (canonical.startswith("/") and not canonical.startswith("//")):
        raise ProductError("canonical_url", "Допускается относительный URL внутри магазина")
    if canonical:
        try:
            safe_link(canonical)
        except ContentError as exc:
            raise ProductError("canonical_url", "Некорректный канонический путь") from exc
    product.name = name
    product.slug = slug
    product.brand_id = brand_id
    product.category_id = category_id
    product.family_id = family_id
    product.description = str(form.get("description", "")).strip()[:10000]
    product.short_description = str(form.get("short_description", "")).strip()[:500]
    product.concentration = concentration
    product.gender = gender
    product.season = season
    product.occasion = occasion
    product.intensity = intensity
    product.is_featured = str(form.get("is_featured", "")).lower() in {"on", "true", "1"}
    product.meta_title = str(form.get("meta_title", "")).strip()[:180] or None
    product.meta_description = str(form.get("meta_description", "")).strip()[:320] or None
    product.canonical_url = canonical or None
    product.status = status
    product.is_active = status == "published"


def _variant_fields(db: Session, form, *, current: ProductVariant | None = None) -> dict:
    sku = str(form.get("sku", "")).strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{1,63}", sku):
        raise ProductError("sku", "SKU: от 2 до 64 латинских букв, цифр, _ или -")
    found = db.scalar(select(ProductVariant.id).where(ProductVariant.sku == sku))
    if found is not None and found != (current.id if current else None):
        raise ProductError("sku", "Этот SKU уже существует")
    try:
        volume = int(str(form.get("volume_ml", "")))
    except ValueError as exc:
        raise ProductError("volume_ml", "Введите объём в миллилитрах") from exc
    if not 1 <= volume <= 10000:
        raise ProductError("volume_ml", "Объём: от 1 до 10000 мл")
    price = parse_som(form.get("price_som", ""), field="price_som")
    previous = parse_som(
        form.get("compare_price_som", ""), field="compare_price_som", optional=True
    )
    if previous is not None and previous <= price:
        raise ProductError("compare_price_som", "Старая цена должна быть больше текущей")
    try:
        stock = int(str(form.get("stock", "0")))
    except ValueError as exc:
        raise ProductError("stock", "Остаток должен быть целым числом") from exc
    if stock < 0 or stock > 10_000_000:
        raise ProductError("stock", "Остаток не может быть отрицательным")
    return dict(
        sku=sku,
        volume_ml=volume,
        price_tyiyn=price,
        compare_at_price_tyiyn=previous,
        stock=stock,
        is_active=str(form.get("is_active", "")).lower() in {"on", "1", "true"},
    )


def save_variant(
    db: Session, product: Product, form, *, variant: ProductVariant | None, actor_id: int
):
    data = _variant_fields(db, form, current=variant)
    duplicate = db.scalar(
        select(ProductVariant.id).where(
            ProductVariant.product_id == product.id,
            ProductVariant.volume_ml == data["volume_ml"],
        )
    )
    if duplicate and duplicate != (variant.id if variant else None):
        raise ProductError("volume_ml", "Такой объём уже есть у товара")
    creating = variant is None
    if creating:
        variant = ProductVariant(product_id=product.id, stock=0)
        db.add(variant)
    before = variant.stock
    for key, value in data.items():
        if key != "stock":
            setattr(variant, key, value)
    db.flush()
    after = data["stock"]
    if before != after:
        variant.stock = after
        db.add(
            StockMovement(
                variant_id=variant.id,
                movement_type="initial" if creating else "adjustment",
                quantity_delta=after - before,
                stock_before=before,
                stock_after=after,
                reason="Создание SKU" if creating else "Корректировка в редакторе товара",
                actor_user_id=actor_id,
            )
        )
    return variant
