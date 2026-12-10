"""Idempotent ÉLIXIR catalog initialization.

Run after migrating:

    uv run alembic upgrade head
    ELIXIR_ADMIN_PASSWORD='strong-password' uv run python -m scripts.seed

The default catalog has real perfumes from data/catalog. Import keeps existing
products, inventory, orders and reviews. A legacy fictional dataset remains
available only for explicit --legacy-demo regression fixtures.
"""

# ruff: noqa: E501  # Curated pipe-delimited perfume dataset keeps one scent per row.

import argparse
import os
import secrets
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.database import SessionLocal  # noqa: E402
from app.models import (  # noqa: E402
    Brand,
    Cart,
    CartItem,
    Category,
    Favorite,
    FragranceFamily,
    FragranceNote,
    Order,
    OrderItem,
    OrderStatusHistory,
    Product,
    ProductImage,
    ProductNote,
    ProductVariant,
    PromoCode,
    PromoCodeUsage,
    Review,
    User,
)
from app.services.inventory import change_stock  # noqa: E402
from app.services.media import get_url, upload  # noqa: E402

DEMO_IMAGES = Path(__file__).resolve().parents[1] / "data/tmp/seed-products"
LEGACY_DEMO_IMAGES = Path(__file__).resolve().parents[1] / "app/static/images/products"

PASSWORD_HASHER = PasswordHasher(
    time_cost=2,
    memory_cost=32768,
    parallelism=2,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)

# All brand identities, scents, origins and retail prices below are fictional demo data.
# Each tuple: slug, invented brand name, invented origin story, 50ml price in KGS.
BRANDS = (
    ("elune", "Maison Élune", "Франция", 10500),
    ("aube", "Atelier Aube", "Франция", 11300),
    ("velours", "Velours Nocturne", "Италия", 9200),
    ("aurum", "Aurum Parfums", "Кыргызстан", 9900),
    ("lumiere", "Lumière XVII", "Франция", 21400),
    ("fleur-du-vent", "Fleur du Vent", "Франция", 28600),
    ("nuit-dor", "Nuit d'Or", "Швейцария", 19700),
    ("oris", "Oris Atelier", "Италия", 22500),
    ("seve", "Sève Botanique", "Франция", 15700),
    ("vespera", "Vespera House", "Великобритания", 13100),
    ("arome", "Arôme Atelier", "Кыргызстан", 24600),
    ("loriente", "L'Oriente", "Оман", 23900),
    ("solis", "Solis Parfums", "Италия", 27500),
)

CATEGORIES = (
    ("women", "Для неё", "Женские композиции от современной классики до высокой парфюмерии."),
    ("men", "Для него", "Характерные свежие, древесные и пряные композиции."),
    ("unisex", "Унисекс", "Ароматы без гендерных рамок: выбор по настроению и нотам."),
)

FAMILIES = (
    ("floral", "Цветочные", "Роза, жасмин, ирис, белые цветы."),
    ("woody", "Древесные", "Кедр, сандал, ветивер, мягкие древесные аккорды."),
    ("amber", "Амбровые", "Тёплые смолы, ваниль, специи, ладан."),
    ("fresh", "Свежие", "Чистые, прохладные и воздушные ароматы."),
    ("citrus", "Цитрусовые", "Бергамот, лимон, мандарин и свежие травы."),
    ("gourmand", "Гурманские", "Кофе, какао, карамель и сладкие акценты."),
    ("aromatic", "Фужерные", "Лаванда, травы, древесина, специи."),
    ("musky", "Мускусные", "Мускус, лёгкие цветы и мягкая кожа."),
)

# Named notes are intentionally translated for Russian product detail pages.
NOTES = {
    "aldehydes": "Альдегиды",
    "almond": "Миндаль",
    "amber": "Амбра",
    "amberwood": "Амбровая древесина",
    "ambrette": "Амбретта",
    "ambroxan": "Амброксан",
    "apple": "Яблоко",
    "basil": "Базилик",
    "benzoin": "Бензоин",
    "bergamot": "Бергамот",
    "blackcurrant": "Чёрная смородина",
    "cardamom": "Кардамон",
    "cashmeran": "Кашмеран",
    "cedar": "Кедр",
    "cinnamon": "Корица",
    "cocoa": "Какао",
    "coconut": "Кокос",
    "coffee": "Кофе",
    "coumarin": "Кумарин",
    "cumin": "Тмин",
    "fig": "Инжир",
    "freesia": "Фрезия",
    "geranium": "Герань",
    "ginger": "Имбирь",
    "green_leaves": "Зелёные листья",
    "green_tea": "Зелёный чай",
    "grapefruit": "Грейпфрут",
    "guaiac": "Гваяковое дерево",
    "honey": "Мёд",
    "hazelnut": "Фундук",
    "herbs": "Травы",
    "incense": "Ладан",
    "iris": "Ирис",
    "jasmine": "Жасмин",
    "juniper": "Можжевельник",
    "lavender": "Лаванда",
    "leather": "Кожа",
    "lemon": "Лимон",
    "lily": "Лилия",
    "mandarin": "Мандарин",
    "magnolia": "Магнолия",
    "marine": "Морской аккорд",
    "melon": "Дыня",
    "mint": "Мята",
    "musk": "Мускус",
    "moss": "Мох",
    "myrrh": "Мирра",
    "nutmeg": "Мускатный орех",
    "neroli": "Нероли",
    "oakmoss": "Дубовый мох",
    "orange_blossom": "Флердоранж",
    "osmanthus": "Османтус",
    "oud": "Уд",
    "patchouli": "Пачули",
    "peach": "Персик",
    "pear": "Груша",
    "peony": "Пион",
    "pepper": "Перец",
    "pink_pepper": "Розовый перец",
    "plum": "Слива",
    "praline": "Пралине",
    "raspberry": "Малина",
    "resin": "Смолы",
    "rhubarb": "Ревень",
    "rosemary": "Розмарин",
    "rose": "Роза",
    "rosewood": "Розовое дерево",
    "rum": "Ром",
    "saffron": "Шафран",
    "salt": "Морская соль",
    "sage": "Шалфей",
    "sandalwood": "Сандал",
    "sugar": "Сахар",
    "spices": "Специи",
    "tea": "Чай",
    "tobacco": "Табак",
    "tonka": "Бобы тонка",
    "tuberose": "Тубероза",
    "vanilla": "Ваниль",
    "vetiver": "Ветивер",
    "violet": "Фиалка",
    "woods": "Древесные ноты",
    "ylang_ylang": "Иланг-иланг",
}

# brand | slug | name | gender | family | concentration | season | occasion |
# intensity | top note(s); heart note(s); base note(s).
# Every product name is invented for this demo; photos can be custom local illustrations.
SCENTS = """
elune|elune-brume-argent|Brume d'Argent|male|fresh|EDT|all|daily|4|bergamot,pepper;lavender,geranium;ambroxan,cedar
elune|elune-rosee-blanche|Rosée Blanche|female|floral|EDP|spring|daily|3|mandarin,bergamot;rose,peony;musk,patchouli
elune|elune-jardin-serein|Jardin Serein|female|floral|EDP|summer|celebration|3|pear,mandarin;jasmine,ylang_ylang;musk,cedar
elune|elune-velours-iris|Velours d'Iris|male|woody|EDP|autumn|evening|4|lavender,iris;pear,ambrette;sandalwood,cedar
aube|aube-premiere|Aube Première|female|floral|EDP|all|celebration|4|aldehydes,neroli;rose,jasmine;sandalwood,vetiver
aube|aube-horizon-azur|Horizon Azur|male|woody|EDP|all|daily|4|grapefruit,lemon;ginger,pepper;cedar,incense
aube|aube-petales-soie|Pétales de Soie|female|amber|EDP|autumn|evening|4|orange_blossom,bergamot;rose,jasmine;patchouli,vanilla
aube|aube-matin-rose|Matin Rosé|female|floral|EDT|spring|daily|2|grapefruit,pear;jasmine,peony;musk,cedar
velours|velours-ambre-imperiale|Ambre Impériale|female|amber|EDP|winter|evening|5|bergamot,lemon;iris,jasmine;vanilla,incense
velours|velours-echo-lavande|Écho de Lavande|female|amber|EDP|autumn|daily|3|lavender,bergamot;iris,jasmine;vanilla,sandalwood
velours|velours-mandarine-vive|Mandarine Vive|unisex|citrus|EDT|summer|daily|2|mandarin,orange_blossom;basil,green_tea;sandalwood,amber
velours|velours-nuit-amande|Nuit d'Amande|male|amber|EDP|autumn|evening|4|almond,bergamot;rose,incense;leather,tonka
aurum|aurum-elan|Élan|female|floral|EDP|all|daily|4|mandarin,lavender;orange_blossom,jasmine;vanilla,musk
aurum|aurum-cafe-obscur|Café Obscur|female|gourmand|EDP|winter|evening|5|pear,pink_pepper;coffee,jasmine;vanilla,cedar
aurum|aurum-clarte-verte|Clarté Verte|male|aromatic|EDP|all|daily|4|apple,ginger;juniper,geranium;amberwood,vetiver
aurum|aurum-nocturne-cardamome|Nocturne Cardamome|male|amber|EDT|autumn|evening|4|cardamom,bergamot;lavender,cedar;vetiver,tonka
lumiere|lumiere-cuir-minuit|Cuir de Minuit|unisex|woody|EDP|winter|evening|5|cardamom,pepper;leather,jasmine;amber,patchouli
lumiere|lumiere-bois-ebene|Bois d'Ébène|unisex|woody|EDP|autumn|evening|4|cardamom,pepper;oud,sandalwood;vanilla,amber
lumiere|lumiere-riviera-neroli|Riviera Néroli|unisex|citrus|EDP|summer|daily|3|bergamot,lemon;neroli,orange_blossom;amber,musk
lumiere|lumiere-tabac-sucre|Tabac Sucré|unisex|amber|EDP|winter|evening|5|tobacco,pepper;vanilla,cocoa;tonka,woods
fleur-du-vent|fleur-eclat-safran|Éclat de Safran|unisex|amber|EDP|winter|celebration|5|saffron,jasmine;amberwood,cedar;resin,musk
fleur-du-vent|fleur-or-liquide|Or Liquide|unisex|musky|EDP|all|daily|3|juniper,pepper;nutmeg,musk;vanilla,amber
fleur-du-vent|fleur-eau-celeste|Eau Céleste|unisex|fresh|EDT|summer|daily|2|bergamot,lemon;freesia,lily;musk,woods
fleur-du-vent|fleur-oud-de-soie|Oud de Soie|unisex|amber|EDP|winter|evening|5|violet,rose;oud,rose;vanilla,benzoin
nuit-dor|nuit-ete-dore|Été Doré|unisex|woody|EDP|summer|daily|3|bergamot,lemon;violet,jasmine;vetiver,cedar
nuit-dor|nuit-eau-nomade|Eau Nomade|unisex|woody|EDP|autumn|daily|3|bergamot,juniper;incense,iris;sandalwood,vanilla
nuit-dor|nuit-sable-minuit|Sable de Minuit|unisex|floral|EDP|spring|daily|3|pear,ambrette;magnolia,violet;musk,cedar
nuit-dor|nuit-toile-blanche|Toile Blanche|unisex|musky|EDP|spring|daily|2|aldehydes,rose;peony,violet;musk,sandalwood
oris|oris-santal-aube|Santal de l'Aube|unisex|woody|EDP|autumn|daily|4|cardamom,iris;violet,sandalwood;cedar,leather
oris|oris-page-treize|Page Treize|unisex|musky|EDP|all|daily|3|pear,apple;ambrette,moss;musk,ambroxan
oris|oris-rose-bois|Rose du Bois|unisex|floral|EDP|spring|evening|4|rose,cumin;vetiver,cedar;musk,oud
oris|oris-the-minuit|Thé de Minuit|unisex|woody|EDP|autumn|daily|4|fig,bergamot;tea,cedar;vetiver,tobacco
seve|seve-feuille-figue|Feuille de Figue|unisex|woody|EDT|summer|daily|2|fig,green_leaves;woods,coconut;cedar,musk
seve|seve-fleur-soir|Fleur du Soir|female|floral|EDP|spring|celebration|4|orange_blossom,rose;tuberose,jasmine;musk,benzoin
seve|seve-rosier-clair|Rosier Clair|female|floral|EDT|spring|daily|2|blackcurrant,bergamot;rose,geranium;musk,cedar
seve|seve-bois-calme|Bois Calme|unisex|woody|EDP|autumn|daily|3|rosewood,spices;sandalwood,cedar;amber,musk
vespera|vespera-sel-sauge|Sel de Sauge|unisex|fresh|Cologne|summer|daily|2|salt,grapefruit;herbs,sage;woods,musk
vespera|vespera-pivoine-douce|Pivoine Douce|female|floral|Cologne|spring|daily|3|apple,pear;peony,jasmine;leather,musk
vespera|vespera-poire-automne|Poire d'Automne|female|floral|Cologne|autumn|daily|2|pear,melon;freesia,rose;patchouli,amber
vespera|vespera-myrrhe-hiver|Myrrhe d'Hiver|unisex|amber|Cologne Intense|winter|evening|4|lavender,almond;myrrh,vanilla;tonka,amber
arome|arome-aventurier|Aventurier|male|woody|EDP|all|celebration|5|apple,blackcurrant;rose,jasmine;oakmoss,ambroxan
arome|arome-cime-argent|Cime d'Argent|unisex|fresh|EDP|summer|daily|2|bergamot,mandarin;tea,blackcurrant;musk,sandalwood
arome|arome-sous-bois-vert|Sous-Bois Vert|male|aromatic|EDP|spring|daily|3|lemon,pepper;violet,iris;cedar,amber
arome|arome-promesse-ivoire|Promesse d'Ivoire|female|floral|EDP|spring|celebration|3|orange_blossom,apple;iris,jasmine;musk,vanilla
loriente|loriente-eclat-cannelle|Éclat de Cannelle|unisex|gourmand|EDP|winter|evening|5|cinnamon,pepper;tonka,praline;vanilla,sandalwood
loriente|loriente-douce-tentation|Douce Tentation|female|gourmand|EDP|winter|evening|4|neroli,bergamot;orange_blossom,rose;sugar,vanilla
loriente|loriente-ombre-cacao|Ombre de Cacao|unisex|gourmand|EDP|winter|evening|5|coffee,rum;cocoa,almond;sandalwood,vanilla
loriente|loriente-fleur-rebelle|Fleur Rebelle|female|floral|EDP|spring|evening|4|osmanthus,peach;jasmine,tuberose;amber,cedar
solis|solis-miroir-dore|Miroir Doré|male|floral|EDP|spring|celebration|4|rosemary,pink_pepper;neroli,jasmine;sandalwood,vetiver
solis|solis-fumee-sacree|Fumée Sacrée|male|amber|EDP|winter|evening|5|bergamot,pepper;incense,amber;oud,leather
solis|solis-voie-velours|Voie de Velours|female|amber|EDP|autumn|evening|5|pear,hazelnut;rose,jasmine;amberwood,vanilla
solis|solis-lys-honneur|Lys d'Honneur|female|floral|EDP|spring|celebration|4|pepper,rhubarb;jasmine,tuberose;incense,vetiver
""".strip()

DEMO_USERS = (
    ("anna@example.test", "Анна", "Асанова", "+996 700 100 101"),
    ("timur@example.test", "Тимур", "Исаков", "+996 700 100 102"),
    ("aida@example.test", "Аида", "Токтогулова", "+996 700 100 103"),
    ("nurlan@example.test", "Нурлан", "Маматов", "+996 700 100 104"),
)

DEMO_REVIEWS = (
    (0, 0, 5, "Элегантный аромат", "Универсальный выбор, хорошо раскрывается в течение дня."),
    (0, 5, 5, "Любимая классика", "Очень приятный шлейф, ощущается дорогим и гармоничным."),
    (0, 12, 4, "Свежо и нежно", "Лёгкое цветочное настроение, отличный вариант на каждый день."),
    (0, 25, 5, "Необычно", "Именно такую древесную композицию давно искала."),
    (0, 37, 4, "Весенний", "Чистый, воздушный аромат, понравилась упаковка."),
    (1, 0, 5, "Стойкость отличная", "Свежий аромат с характером, всё как ожидал."),
    (1, 6, 4, "Хорошая композиция", "Тёплая база и интересное раскрытие."),
    (1, 14, 5, "На каждый день", "Свежий старт, древесная база, универсальный."),
    (1, 32, 5, "Благородный", "Нравится спокойный древесный профиль."),
    (1, 40, 5, "Подарок", "Заказ оформился быстро, аромат впечатлил."),
    (2, 1, 5, "Очень нежный", "Цветочный букет без лишней тяжести."),
    (2, 10, 4, "Для лета", "Мандарин звучит ярко, хочется носить каждый день."),
    (2, 20, 5, "Праздничный", "Очень красивый аромат для вечера."),
    (2, 35, 5, "Приятный", "Чистый и мягкий, прекрасно подходит офису."),
    (2, 50, 4, "Выразительный", "Тёплый, интересный, с долгим шлейфом."),
    (3, 3, 5, "На осень", "Понравилась плотная древесная база."),
    (3, 18, 5, "Летняя свежесть", "Цитрусовый и живой без резкости."),
    (3, 23, 4, "Красивый подарок", "Флакон и композиция производят впечатление."),
    (3, 42, 5, "Супер", "Очень свежий, запоминающийся аромат."),
    (3, 49, 4, "Характерный", "Яркий и глубокий, точно вечерний."),
)


def _get_or_create(db: Session, model: type, field: str, value: object, **fields):
    obj = db.scalar(select(model).where(getattr(model, field) == value))
    if obj is None:
        obj = model(**{field: value}, **fields)
        db.add(obj)
        db.flush()
    return obj


def _seed_reference_data(db: Session) -> tuple[dict, dict, dict, dict]:
    brands = {
        slug: _get_or_create(
            db,
            Brand,
            "slug",
            slug,
            name=name,
            country=country,
            description=f"{name} — авторский парфюмерный бренд демонстрационного каталога ÉLIXIR.",
        )
        for slug, name, country, _ in BRANDS
    }
    categories = {
        slug: _get_or_create(db, Category, "slug", slug, name=name, description=description)
        for slug, name, description in CATEGORIES
    }
    families = {
        slug: _get_or_create(db, FragranceFamily, "slug", slug, name=name, description=desc)
        for slug, name, desc in FAMILIES
    }
    notes = {
        slug: _get_or_create(db, FragranceNote, "slug", slug, name=name)
        for slug, name in NOTES.items()
    }
    return brands, categories, families, notes


def _seed_products(
    db: Session, brands: dict, categories: dict, families: dict, notes: dict
) -> list[Product]:
    prices = {slug: price for slug, _name, _country, price in BRANDS}
    products: list[Product] = []
    for index, row in enumerate(SCENTS.splitlines()):
        parts = row.strip().split("|")
        if len(parts) != 10:
            raise ValueError(f"Invalid perfume seed row {index + 1}: {row}")
        (
            brand_slug,
            slug,
            name,
            gender,
            family_slug,
            concentration,
            season,
            occasion,
            intensity,
            notes_text,
        ) = parts
        fragrance = [
            [item.strip() for item in group.split(",") if item.strip()]
            for group in notes_text.split(";")
        ]
        if len(fragrance) != 3 or any(not group for group in fragrance):
            raise ValueError(f"Expected top/heart/base fragrance notes for {slug}")
        for group in fragrance:
            for note_slug in group:
                if note_slug not in notes:
                    raise ValueError(f"Untranslated fragrance note {note_slug} in {slug}")
        brand = brands[brand_slug]
        family = families[family_slug]
        category_slug = {"female": "women", "male": "men", "unisex": "unisex"}[gender]
        top_display = ", ".join(notes[n].name.lower() for n in fragrance[0])
        heart_display = ", ".join(notes[n].name.lower() for n in fragrance[1])
        base_display = ", ".join(notes[n].name.lower() for n in fragrance[2])
        product = _get_or_create(
            db,
            Product,
            "slug",
            slug,
            name=name,
            description=(
                f"{name} от {brand.name} — {family.name.lower()} аромат. "
                f"В начале: {top_display}; в сердце: {heart_display}; "
                f"в базе: {base_display}. Композиция для знакомства с нишевой "
                "и дизайнерской парфюмерией."
            ),
            brand_id=brand.id,
            category_id=categories[category_slug].id,
            family_id=family.id,
            gender=gender,
            concentration=concentration,
            season=season,
            occasion=occasion,
            intensity=int(intensity),
            is_featured=index % 4 == 0,
        )
        products.append(product)
        if not db.scalar(select(ProductImage).where(ProductImage.product_id == product.id)):
            demo_path = DEMO_IMAGES / f"{slug}.webp"
            if not demo_path.is_file():
                demo_path = LEGACY_DEMO_IMAGES / f"{slug}.webp"
            if demo_path.is_file():
                alt_text = f"Флакон {brand.name} {name}"
                asset = upload(
                    db,
                    demo_path.read_bytes(),
                    demo_path.name,
                    asset_type="products",
                    alt_text=alt_text,
                )
                db.add(
                    ProductImage(
                        product_id=product.id,
                        media_asset_id=asset.id,
                        path=get_url(asset),
                        alt_text=alt_text,
                        sort_order=0,
                        is_primary=True,
                    )
                )
        for size_ml in (50, 100):
            sku = f"ELX-{slug.upper()}-{size_ml}"
            price_som = prices[brand_slug] + (index % 4) * 520
            if size_ml == 100:
                price_som = price_som * 16 // 10
            _get_or_create(
                db,
                ProductVariant,
                "sku",
                sku,
                product_id=product.id,
                volume_ml=size_ml,
                price_tyiyn=price_som * 100,
                stock=7 + (index % 8) + (size_ml == 50) * 4,
                is_active=True,
            )
        for phase, group in zip(("top", "heart", "base"), fragrance, strict=True):
            for order, note_slug in enumerate(group):
                note = notes[note_slug]
                if db.get(ProductNote, (product.id, note.id, phase)) is None:
                    db.add(
                        ProductNote(
                            product_id=product.id,
                            note_id=note.id,
                            phase=phase,
                            sort_order=order,
                        )
                    )
    db.flush()
    return products


def _seed_admin(db: Session) -> None:
    """Create the configured shop administrator without demo customer accounts."""
    admin_password = os.environ.get("ELIXIR_ADMIN_PASSWORD")
    if not admin_password:
        print("Администратор пропущен: задайте ELIXIR_ADMIN_PASSWORD (12+ символов).")
        return
    if len(admin_password) < 12:
        raise ValueError("ELIXIR_ADMIN_PASSWORD must contain at least 12 characters")
    email = os.environ.get("ELIXIR_ADMIN_EMAIL", "admin@elixir.example.test").strip().lower()
    admin = db.scalar(select(User).where(User.email == email))
    if admin is None:
        db.add(
            User(
                email=email,
                password_hash=PASSWORD_HASHER.hash(admin_password),
                first_name="Администратор",
                last_name="ÉLIXIR",
                role="admin",
                admin_role="owner",
            )
        )
    else:
        if admin.role != "admin":
            raise ValueError(
                "ELIXIR_ADMIN_EMAIL принадлежит покупателю; выберите другой email "
                "для администратора"
            )
        if admin.admin_role is None:
            admin.admin_role = "owner"
        try:
            password_matches = PASSWORD_HASHER.verify(admin.password_hash, admin_password)
        except (InvalidHashError, VerificationError):
            password_matches = False
        if not password_matches:
            admin.password_hash = PASSWORD_HASHER.hash(admin_password)
    db.flush()


def _seed_users(db: Session) -> tuple[list[User], set[int]]:
    raw_password = os.environ.get("ELIXIR_DEMO_PASSWORD")
    if raw_password is None:
        raw_password = secrets.token_urlsafe(20)
    if len(raw_password) < 12:
        raise ValueError("ELIXIR_DEMO_PASSWORD must contain at least 12 characters")
    users = []
    new_user_ids: set[int] = set()
    for email, first_name, last_name, phone in DEMO_USERS:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(
                email=email,
                password_hash=PASSWORD_HASHER.hash(raw_password),
                first_name=first_name,
                last_name=last_name,
                phone=phone,
                role="customer",
            )
            db.add(user)
            db.flush()
            new_user_ids.add(user.id)
        users.append(user)
    if new_user_ids and not os.environ.get("ELIXIR_DEMO_PASSWORD"):
        print(f"Разовый пароль новых демо-клиентов: {raw_password}")

    _seed_admin(db)
    return users, new_user_ids


def _seed_promos(db: Session) -> dict[str, PromoCode]:
    specs = (
        ("ELIXIR10", "percent", 10, 800000, None, 200, 1, None),
        ("WELCOME15", "percent", 15, 1200000, 350000, 300, 1, None),
        ("GIFT1000", "fixed", 100000, 1500000, None, 150, 1, None),
    )
    return {
        code: _get_or_create(
            db,
            PromoCode,
            "code",
            code,
            discount_type=kind,
            discount_value=value,
            min_subtotal_tyiyn=minimum,
            max_discount_tyiyn=maximum,
            usage_limit=usage_limit,
            per_user_limit=per_user_limit,
            expires_at=expiry,
        )
        for code, kind, value, minimum, maximum, usage_limit, per_user_limit, expiry in specs
    }


def _seed_carts_favorites_reviews(
    db: Session, users: list[User], products: list[Product], new_user_ids: set[int]
) -> None:
    for i, user in enumerate(users):
        if user.id not in new_user_ids:
            # A returning customer's deleted favorites / emptied cart must stay deleted.
            continue
        for j in ((i * 7) % len(products), (i * 7 + 3) % len(products)):
            if db.get(Favorite, (user.id, products[j].id)) is None:
                db.add(Favorite(user_id=user.id, product_id=products[j].id))
        cart = _get_or_create(db, Cart, "user_id", user.id, guest_token=None)
        for j in ((i * 11 + 2) % len(products), (i * 11 + 8) % len(products)):
            variant = db.scalar(
                select(ProductVariant).where(
                    ProductVariant.product_id == products[j].id,
                    ProductVariant.volume_ml == 50,
                )
            )
            if (
                db.scalar(
                    select(CartItem).where(
                        CartItem.cart_id == cart.id,
                        CartItem.variant_id == variant.id,
                    )
                )
                is None
            ):
                db.add(CartItem(cart_id=cart.id, variant_id=variant.id, quantity=1))
    for user_idx, product_idx, rating, title, body in DEMO_REVIEWS:
        user = users[user_idx]
        if user.id not in new_user_ids:
            continue
        product = products[product_idx]
        if (
            db.scalar(
                select(Review).where(Review.user_id == user.id, Review.product_id == product.id)
            )
            is None
        ):
            db.add(
                Review(
                    user_id=user.id,
                    product_id=product.id,
                    rating=rating,
                    title=title,
                    text=body,
                    is_approved=True,
                    moderation_status="published",
                )
            )


def _seed_orders(db: Session, users: list[User], products: list[Product], promos: dict) -> None:
    order_specs = (
        ("seed-order-0001", 0, "delivered", [(0, 50, 1), (5, 100, 1)], "ELIXIR10"),
        ("seed-order-0002", 1, "processing", [(14, 50, 1), (40, 50, 1)], None),
        ("seed-order-0003", 2, "cancelled", [(2, 100, 1)], None),
        ("seed-order-0004", 3, "pending", [(31, 50, 1), (39, 100, 1)], None),
    )
    for seed_key, user_idx, state, basket, promo_code in order_specs:
        if db.scalar(select(Order).where(Order.idempotency_key == seed_key)):
            continue
        user = users[user_idx]
        details = []
        for product_idx, volume_ml, qty in basket:
            product = products[product_idx]
            variant = db.scalar(
                select(ProductVariant).where(
                    ProductVariant.product_id == product.id,
                    ProductVariant.volume_ml == volume_ml,
                )
            )
            details.append((product, variant, qty))
        subtotal = sum(variant.price_tyiyn * qty for _, variant, qty in details)
        discount = subtotal // 10 if promo_code else 0
        promo = promos.get(promo_code)
        order = Order(
            order_number=f"DEMO-{seed_key[-4:]}",
            user_id=user.id,
            status=state,
            payment_status="demo_paid" if state == "delivered" else "cash_on_delivery",
            customer_email=user.email,
            recipient_name=f"{user.first_name} {user.last_name}",
            contact_phone=user.phone or "+996 700 100 000",
            delivery_address=f"ул. Демонстрационная, д. {user_idx + 10}",
            delivery_city="Бишкек",
            delivery_method="courier",
            payment_method="cash_on_delivery",
            customer_comment="Пример заказа из демонстрационных данных.",
            subtotal_tyiyn=subtotal,
            discount_tyiyn=discount,
            delivery_fee_tyiyn=0,
            total_tyiyn=subtotal - discount,
            promo_code_id=promo.id if promo else None,
            promo_code_snapshot=promo_code,
            idempotency_key=seed_key,
            cancelled_at=datetime.now(UTC) if state == "cancelled" else None,
        )
        db.add(order)
        db.flush()
        # Split order discount across lines deterministically, preserving all snapshots.
        remaining_discount = discount
        for i, (product, variant, qty) in enumerate(details):
            gross = variant.price_tyiyn * qty
            line_discount = (
                remaining_discount if i == len(details) - 1 else gross * discount // subtotal
            )
            remaining_discount -= line_discount
            db.add(
                OrderItem(
                    order_id=order.id,
                    variant_id=variant.id,
                    product_name=product.name,
                    brand_name=product.brand.name,
                    sku=variant.sku,
                    volume_ml=variant.volume_ml,
                    quantity=qty,
                    unit_price_tyiyn=variant.price_tyiyn,
                    discount_tyiyn=line_discount,
                    line_total_tyiyn=gross - line_discount,
                )
            )
        statuses = {
            "delivered": ["pending", "confirmed", "processing", "shipped", "delivered"],
            "processing": ["pending", "confirmed", "processing"],
            "cancelled": ["pending", "cancelled"],
            "pending": ["pending"],
        }[state]
        previous = None
        for new_state in statuses:
            db.add(
                OrderStatusHistory(
                    order_id=order.id,
                    old_status=previous,
                    new_status=new_state,
                    changed_by_user_id=None,
                    comment="Пример истории статусов.",
                )
            )
            previous = new_state
        if promo:
            db.add(
                PromoCodeUsage(
                    promo_code_id=promo.id,
                    user_id=user.id,
                    order_id=order.id,
                    discount_tyiyn=discount,
                )
            )
            promo.used_count += 1
        if state != "cancelled":
            for _product, variant, qty in details:
                change_stock(
                    db,
                    variant,
                    -qty,
                    movement_type="sale",
                    actor_id=user.id,
                    order_id=order.id,
                    reason="Демонстрационный заказ",
                )


def seed_legacy() -> dict[str, int]:
    """Legacy fixture for regression tests. Never invoked by default."""
    with SessionLocal() as db, db.begin():
        brands, categories, families, notes = _seed_reference_data(db)
        products = _seed_products(db, brands, categories, families, notes)
        users, new_user_ids = _seed_users(db)
        promos = _seed_promos(db)
        _seed_carts_favorites_reviews(db, users, products, new_user_ids)
        _seed_orders(db, users, products, promos)
        db.flush()
        models = (
            Brand,
            Category,
            Product,
            ProductVariant,
            FragranceNote,
            ProductNote,
            User,
            Review,
            Order,
            OrderItem,
            PromoCode,
            PromoCodeUsage,
        )
        counts = {
            model.__tablename__: db.scalar(select(func.count()).select_from(model))
            for model in models
        }
        variants_by_product = Counter(
            row.product_id for row in db.scalars(select(ProductVariant)).all()
        )
        assert len(products) >= 40
        assert len(brands) >= 10
        assert all(variants_by_product[product.id] >= 2 for product in products)
    return counts


def seed() -> dict[str, int]:
    """Initialize the real catalog and an admin, preserving previous edits."""
    from scripts.import_catalog import import_catalog, load_catalog

    catalog = load_catalog()
    with SessionLocal() as db, db.begin():
        _seed_admin(db)
    return import_catalog(catalog)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--legacy-demo", action="store_true", help="Вымышленный каталог для старых тестов"
    )
    options = parser.parse_args()
    totals = seed_legacy() if options.legacy_demo else seed()
    print("ÉLIXIR seed:", ", ".join(f"{key}={value}" for key, value in totals.items()))
