"""Validated, typed, database-backed storefront settings."""

import re
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from app.models import SiteSetting

# type, default, human-facing category, caption
SETTING_FIELDS: dict[str, tuple[str, str, str, str]] = {
    "store.name": ("text", "ÉLIXIR", "Основное", "Название магазина"),
    "store.tagline": ("text", "Парфюмерия с характером", "Основное", "Слоган"),
    "store.phone": ("text", "+996", "Основное", "Телефон"),
    "store.email": ("email", "", "Основное", "Почта"),
    "store.address": ("text", "Бишкек, Кыргызстан", "Основное", "Адрес"),
    "store.hours": ("text", "Ежедневно", "Основное", "Режим работы"),
    "store.currency": ("currency", "KGS", "Основное", "Валюта"),
    "store.instagram": ("url", "", "Основное", "Instagram"),
    "store.telegram": ("url", "", "Основное", "Telegram"),
    "delivery.courier_enabled": ("bool", "true", "Доставка", "Курьерская доставка"),
    "delivery.pickup_enabled": ("bool", "true", "Доставка", "Самовывоз"),
    "delivery.courier_fee_tyiyn": ("som", "20000", "Доставка", "Стоимость доставки, сом"),
    "delivery.free_threshold_tyiyn": (
        "som",
        "0",
        "Доставка",
        "Бесплатная доставка от, сом (0 — выключено)",
    ),
    "delivery.pickup_address": ("text", "Бишкек", "Доставка", "Адрес самовывоза"),
    "payment.cash_enabled": ("bool", "true", "Оплата", "Оплата при получении"),
    "payment.demo_enabled": ("bool", "true", "Оплата", "Демонстрационная онлайн-оплата"),
    "ui.announcement": ("text", "Ароматы, которые остаются с вами", "Интерфейс", "Сообщение"),
    "ui.logo_media_id": ("media", "", "Интерфейс", "Логотип из медиатеки"),
    "ui.hero_media_id": ("media", "", "Интерфейс", "Фото главного баннера из медиатеки"),
    "ui.footer_note": ("text", "Искусство выбирать аромат", "Интерфейс", "Текст в подвале"),
}


def value(db: Session, key: str) -> str:
    if key not in SETTING_FIELDS:
        raise KeyError(f"Настройка {key} не существует")
    saved = db.get(SiteSetting, key)
    return saved.value if saved else SETTING_FIELDS[key][1]


def truth(db: Session, key: str) -> bool:
    return value(db, key) == "true"


def integer(db: Session, key: str) -> int:
    return int(value(db, key))


def validate_setting(key: str, raw: str) -> str:
    if key not in SETTING_FIELDS:
        raise ValueError("Неизвестная настройка")
    kind = SETTING_FIELDS[key][0]
    stripped = str(raw).strip()
    if kind == "bool":
        if stripped.lower() not in {"true", "false", "1", "0", "on", "off"}:
            raise ValueError("Некорректное логическое значение")
        return "true" if stripped.lower() in {"true", "1", "on"} else "false"
    if kind == "currency":
        if stripped != "KGS":
            raise ValueError("В магазине поддерживается валюта KGS")
        return stripped
    if kind == "som":
        try:
            quantity = Decimal(stripped.replace(",", "."))
        except (InvalidOperation, ValueError) as exc:
            raise ValueError("Введите сумму в сомах") from exc
        if (
            not quantity.is_finite()
            or quantity < 0
            or quantity.as_tuple().exponent < -2
            or quantity > 10000000
        ):
            raise ValueError("Некорректная сумма")
        return str(int(quantity * 100))
    if kind == "email" and stripped:
        if len(stripped) > 254 or not re.fullmatch(
            r"[^\s@]+@[^\s@]+\.[^\s@]+", stripped, flags=re.ASCII
        ):
            raise ValueError("Введите действительный email")
    if kind == "url" and stripped:
        parsed = urlsplit(stripped)
        if (
            parsed.scheme != "https"
            or not parsed.netloc
            or parsed.username
            or parsed.password
            or "\\" in stripped
            or len(stripped) > 512
        ):
            raise ValueError("Укажите безопасную HTTPS-ссылку")
    if kind == "media":
        if stripped and (not stripped.isdecimal() or int(stripped) <= 0):
            raise ValueError("Выберите логотип из медиатеки")
    if len(stripped) > 512:
        raise ValueError("Максимальная длина настройки — 512 символов")
    return stripped


def set_value(db: Session, key: str, raw: str) -> str:
    parsed = validate_setting(key, raw)
    setting = db.get(SiteSetting, key)
    if setting is None:
        setting = SiteSetting(key=key)
        db.add(setting)
    setting.value = parsed
    setting.value_type = SETTING_FIELDS[key][0]
    return parsed


def get_delivery_fee(db: Session, delivery_method: str, subtotal_tyiyn: int) -> int:
    """Compute before checkout and persist the final fee in the order snapshot."""
    if delivery_method == "pickup":
        if not truth(db, "delivery.pickup_enabled"):
            raise ValueError("Самовывоз сейчас недоступен")
        return 0
    if delivery_method != "courier" or not truth(db, "delivery.courier_enabled"):
        raise ValueError("Выбранный способ доставки недоступен")
    free_threshold = integer(db, "delivery.free_threshold_tyiyn")
    if free_threshold > 0 and subtotal_tyiyn >= free_threshold:
        return 0
    return integer(db, "delivery.courier_fee_tyiyn")


def delivery_methods(db: Session, subtotal_tyiyn: int) -> list[dict]:
    options = []
    if truth(db, "delivery.courier_enabled"):
        options.append(
            {
                "key": "courier",
                "label": "Курьерская доставка",
                "fee": get_delivery_fee(db, "courier", subtotal_tyiyn),
            }
        )
    if truth(db, "delivery.pickup_enabled"):
        options.append({"key": "pickup", "label": "Самовывоз", "fee": 0})
    return options
