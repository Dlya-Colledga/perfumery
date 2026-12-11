"""Content validation and storefront publication rules."""

import re
from datetime import UTC, datetime
from random import sample
from urllib.parse import unquote, urlsplit

from markupsafe import Markup, escape
from sqlalchemy import or_, select

from app.models import (
    Banner,
    Brand,
    Category,
    Collection,
    MediaAsset,
    Page,
    Product,
    ProductImage,
    ProductVariant,
    SiteSetting,
)
from app.services.media import MediaError, safe_path

STATUSES = ("draft", "published", "archived")
PLACEMENTS = ("home", "offers", "bottom")
SECTIONS = (
    "intro",
    "featured",
    "finder",
    "new",
    "offers",
    "collections",
    "statement",
    "gift",
    "pages",
)
HOME_DEFAULTS = {
    "hero_title": "Ваш аромат. Ваша история.",
    "hero_description": (
        "Тонкие детали, незабываемые впечатления. Откройте аромат, который звучит именно как вы."
    ),
    "featured_title": "Особенные ароматы",
    "new_title": "Новые впечатления",
    "offers_title": "Специальные предложения",
    "offers_collection": "",
    **{f"show_{section}": "1" for section in SECTIONS},
}


class ContentError(ValueError):
    pass


def safe_link(value):
    value = value.strip()
    if not value:
        return None
    if len(value) > 512 or re.search(r"[\s\\\x00-\x1f\x7f]", value):
        raise ContentError("Недопустимая ссылка")
    decoded = value
    while (next_value := unquote(decoded)) != decoded:
        decoded = next_value
    if re.search(r"[\\\x00-\x1f\x7f]", decoded):
        raise ContentError("Недопустимая ссылка")
    try:
        parsed = urlsplit(value)
        if value.startswith("/") and not decoded.startswith("//") and not parsed.netloc:
            return value
        if (
            parsed.scheme == "https"
            and parsed.hostname
            and not parsed.username
            and not parsed.password
            and "%" not in parsed.netloc
        ):
            _ = parsed.port
            return value
    except ValueError:
        pass
    raise ContentError("Допустима локальная ссылка или HTTPS")


def text_field(form, key, limit=200, required=False):
    value = str(form.get(key, "")).strip()
    if len(value) > limit or (required and not value):
        raise ContentError(f"Проверьте поле {key}")
    return value


def slug_field(form):
    slug = text_field(form, "slug", 180, True)
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ContentError("Адрес: латинские буквы, цифры и дефисы")
    return slug


def number(value, label="порядок"):
    try:
        result = int(value)
        if 0 <= result <= 1_000_000:
            return result
    except (TypeError, ValueError):
        pass
    raise ContentError(f"Неверное значение: {label}")


def media_id(db, value):
    if not value:
        return None
    key = number(value, "медиа")
    if db.get(MediaAsset, key) is None:
        raise ContentError("Изображение не найдено")
    return key


def date_field(form, key):
    raw = str(form.get(key, "")).strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
        return dt.astimezone(UTC).replace(tzinfo=None) if dt.tzinfo else dt
    except ValueError as exc:
        raise ContentError("Некорректная дата") from exc


def status_field(form):
    status = form.get("status", "draft")
    if status not in STATUSES:
        raise ContentError("Неизвестный статус")
    return status


def save_banner(db, banner, form):
    banner.title = text_field(form, "title", required=True)
    banner.subtitle = text_field(form, "subtitle", 500)
    banner.description = text_field(form, "description", 2000)
    banner.placement = form.get("placement", "home")
    if banner.placement not in PLACEMENTS:
        raise ContentError("Неизвестная позиция")
    banner.link_url = safe_link(text_field(form, "link_url", 512))
    banner.link_text = text_field(form, "link_text", 120) or None
    if bool(banner.link_url) != bool(banner.link_text):
        raise ContentError("Укажите ссылку и текст кнопки вместе")
    banner.media_asset_id = media_id(db, form.get("media_asset_id"))
    banner.mobile_media_asset_id = media_id(db, form.get("mobile_media_asset_id"))
    banner.starts_at = date_field(form, "starts_at")
    banner.ends_at = date_field(form, "ends_at")
    if banner.starts_at and banner.ends_at and banner.ends_at <= banner.starts_at:
        raise ContentError("Окончание должно быть позже начала")
    banner.sort_order = number(form.get("sort_order", 0))
    banner.is_active = form.get("is_active") == "on"
    db.add(banner)


def save_collection(db, collection, form):
    collection.name = text_field(form, "name", required=True)
    collection.slug = slug_field(form)
    collection.description = text_field(form, "description", 5000)
    collection.status = status_field(form)
    collection.is_active = collection.status == "published"
    collection.media_asset_id = media_id(db, form.get("media_asset_id"))
    collection.sort_order = number(form.get("sort_order", 0))
    db.add(collection)


def save_page(db, page, form):
    page.title = text_field(form, "title", required=True)
    page.slug = slug_field(form)
    page.content = text_field(form, "content", 50_000)
    page.meta_title = text_field(form, "meta_title", 255) or None
    page.meta_description = text_field(form, "meta_description", 500) or None
    page.status = status_field(form)
    page.is_published = page.status == "published"
    db.add(page)


def active_banners(db, placement, now=None):
    now = now or datetime.now(UTC)
    if now.tzinfo:
        now = now.astimezone(UTC).replace(tzinfo=None)
    return db.scalars(
        select(Banner)
        .where(
            Banner.placement == placement,
            Banner.is_active.is_(True),
            or_(Banner.starts_at.is_(None), Banner.starts_at <= now),
            or_(Banner.ends_at.is_(None), Banner.ends_at > now),
        )
        .order_by(Banner.sort_order, Banner.id)
    ).all()


def public_link(value):
    """Fail closed for invalid legacy or manually edited database values."""
    try:
        return safe_link(value or "")
    except ContentError:
        return None


def published_collections(db):
    return db.scalars(
        select(Collection)
        .where(Collection.status == "published", Collection.is_active.is_(True))
        .order_by(Collection.sort_order, Collection.id)
    ).all()


def published_pages(db):
    return db.scalars(
        select(Page)
        .where(Page.status == "published", Page.is_published.is_(True))
        .order_by(Page.title, Page.id)
    ).all()


def home_settings(db):
    settings = dict(HOME_DEFAULTS)
    for row in db.scalars(
        select(SiteSetting).where(SiteSetting.key.in_([f"home.{key}" for key in settings]))
    ):
        settings[row.key.removeprefix("home.")] = row.value
    return settings


def save_home(db, form):
    for key in HOME_DEFAULTS:
        if key.startswith("show_"):
            value = "1" if form.get(key) == "on" else "0"
        else:
            value = text_field(form, key, 1000)
        if key == "offers_collection" and value and not db.get(Collection, number(value)):
            raise ContentError("Коллекция не найдена")
        db.merge(SiteSetting(key=f"home.{key}", value=value, value_type="string"))


def collection_products(collection):
    return [
        item.product
        for item in sorted(collection.products, key=lambda item: (item.sort_order, item.product_id))
        if item.product.is_active
        and item.product.status == "published"
        and item.product.brand.status == "published"
        and item.product.category.status == "published"
    ]


def public_product_conditions():
    return (
        Product.is_active.is_(True),
        Product.status == "published",
        Product.brand.has(Brand.status == "published"),
        Product.category.has(Category.status == "published"),
    )


def random_home_editorial_photos(db, count=2):
    """Select distinct real product photographs for homepage editorial slots.

    Read only from published catalog media; never duplicate or mutate image files.
    Sampling on every request makes an ordinary page reload choose anew.
    """
    candidates = db.execute(
        select(Product.name, MediaAsset)
        .join(ProductImage, ProductImage.product_id == Product.id)
        .join(MediaAsset, MediaAsset.id == ProductImage.media_asset_id)
        .where(*public_product_conditions(), ProductImage.is_primary.is_(True))
        .order_by(Product.id)
    ).all()
    available = []
    for name, asset in candidates:
        try:
            if safe_path(asset.storage_key).is_file():
                available.append({"src": asset.url, "alt": f"{name} — флакон аромата"})
        except MediaError:
            # A stale media record must not break the public homepage.
            continue
    return sample(available, min(count, len(available)))


def offer_products(db, collection):
    if collection:
        return collection_products(collection)
    return db.scalars(
        select(Product)
        .where(
            *public_product_conditions(),
            Product.variants.any(
                (ProductVariant.compare_at_price_tyiyn > ProductVariant.price_tyiyn)
                & ProductVariant.is_active.is_(True)
            ),
        )
        .order_by(Product.id)
        .limit(8)
    ).all()


def render_content(source):
    """Small safe Markdown subset: headings, paragraphs, bold and italic; no raw HTML."""
    blocks = []
    for line in source.splitlines():
        line = line.strip()
        if not line:
            continue
        heading = re.match(r"^(#{1,5})\s+(.+)$", line)
        tag = f"h{len(heading[1]) + 1}" if heading else "p"
        body = str(escape(heading[2] if heading else line))
        body = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", body)
        body = re.sub(r"(?<!\*)\*([^*]+)\*", r"<em>\1</em>", body)
        blocks.append(f"<{tag}>{body}</{tag}>")
    return Markup("\n".join(blocks))
