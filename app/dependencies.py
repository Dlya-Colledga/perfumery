"""Shared request context, session authentication and CSRF enforcement."""

import hmac
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.core.security import (
    CSRF_COOKIE,
    GUEST_COOKIE,
    SESSION_COOKIE,
    SESSION_MAX_AGE,
    random_token,
    sign_cookie,
    token_hash,
    verified_cookie,
)
from app.core.settings import get_settings
from app.models import Session as LoginSession
from app.models import User

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def som(value: int | None) -> str:
    """Format integral tyiyn without ever converting money to float."""
    quotient, remainder = divmod(int(value or 0), 100)
    digits = f"{quotient:,}".replace(",", " ")
    return f"{digits},{remainder:02d} сом" if remainder else f"{digits} сом"


templates.env.filters["som"] = som


def telephone_href(raw: str | None) -> str:
    """Return a safe dial URI for a complete phone; skip unfilled +996 prefixes."""
    value = str(raw or "").strip()
    normalized = re.sub(r"[\s().-]", "", value)
    if re.fullmatch(r"\+996\d{9}", normalized):
        return "tel:" + normalized
    if re.fullmatch(r"\+\d{10,15}", normalized):
        return "tel:" + normalized
    return ""


templates.env.filters["telephone_href"] = telephone_href

DISPLAY_STATUS = {
    "pending": "Ожидает подтверждения",
    "confirmed": "Подтверждён",
    "processing": "Комплектуется",
    "shipped": "Передан в доставку",
    "delivered": "Доставлен",
    "cancelled": "Отменён",
    "demo_pending": "Ожидает демонстрационной оплаты",
    "demo_paid": "Демонстрационная оплата выполнена",
    "cash_on_delivery": "Наличными при получении",
    "pickup": "Самовывоз",
    "courier": "Курьерская доставка",
    "cash": "Наличными",
    "demo_online": "Демонстрационная онлайн-оплата",
}
templates.env.filters["status_ru"] = lambda value: DISPLAY_STATUS.get(value, value or "—")

FIELD_LABELS = {
    "name": "Название",
    "slug": "Адрес страницы",
    "description": "Описание",
    "brand_id": "Бренд",
    "category_id": "Категория",
    "family_id": "Семейство аромата",
    "product_id": "Аромат",
    "concentration": "Концентрация",
    "gender": "Категория по полу",
    "season": "Сезон",
    "occasion": "Случай",
    "intensity": "Интенсивность",
    "is_featured": "Показывать на главной",
    "is_active": "Активен",
    "sku": "Артикул (SKU)",
    "volume_ml": "Объём, мл",
    "price_tyiyn": "Цена, тыйын",
    "compare_at_price_tyiyn": "Старая цена, тыйын",
    "stock": "Остаток на складе",
    "country": "Страна",
    "path": "Файл изображения",
    "alt_text": "Описание изображения",
    "sort_order": "Порядок",
    "is_primary": "Главная фотография",
    "code": "Код",
    "discount_type": "Тип скидки",
    "discount_value": "Размер скидки",
    "min_subtotal_tyiyn": "Минимальная сумма, тыйын",
    "max_discount_tyiyn": "Максимальная скидка, тыйын",
    "usage_limit": "Общий лимит",
    "per_user_limit": "Лимит на покупателя",
    "starts_at": "Действует с",
    "expires_at": "Действует до",
    "first_name": "Имя",
    "last_name": "Фамилия",
    "phone": "Телефон",
    "role": "Роль",
    "rating": "Оценка",
    "text": "Текст отзыва",
    "is_approved": "Одобрен модератором",
}
templates.env.filters["field_ru"] = lambda value: FIELD_LABELS.get(value, value)


def prepare_context(request: Request, db: OrmSession) -> None:
    """Bind current user and a per-session CSRF secret to every dynamic page."""
    request.state.user = None
    request.state.login_session = None
    session_cookie = request.cookies.get(SESSION_COOKIE)
    if session_cookie:
        auth_session = db.scalar(
            select(LoginSession).where(LoginSession.token_hash == token_hash(session_cookie))
        )
        if auth_session and auth_session.expires_at > datetime.now(UTC).replace(tzinfo=None):
            user = db.get(User, auth_session.user_id)
            if user and user.is_active:
                request.state.user = user
                request.state.login_session = auth_session
    request.state.guest_token = verified_cookie(request.cookies.get(GUEST_COOKIE))
    request.state.new_guest_token = None
    if not request.state.guest_token:
        request.state.new_guest_token = random_token()
        request.state.guest_token = request.state.new_guest_token

    csrf = verified_cookie(request.cookies.get(CSRF_COOKIE))
    request.state.new_guest_csrf = None
    if not csrf:
        csrf = random_token()
        request.state.new_guest_csrf = csrf
    request.state.csrf_token = (
        request.state.login_session.csrf_token if request.state.login_session else csrf
    )


def context_cookies(request: Request, response: HTMLResponse) -> None:
    secure = get_settings().secure_cookies or request.url.scheme == "https"
    if getattr(request.state, "new_guest_token", None):
        response.set_cookie(
            GUEST_COOKIE,
            sign_cookie(request.state.new_guest_token),
            max_age=SESSION_MAX_AGE,
            httponly=True,
            secure=secure,
            samesite="lax",
        )
    if getattr(request.state, "new_guest_csrf", None):
        response.set_cookie(
            CSRF_COOKIE,
            sign_cookie(request.state.new_guest_csrf),
            max_age=SESSION_MAX_AGE,
            httponly=True,
            secure=secure,
            samesite="lax",
        )


def render(request: Request, template: str, status_code: int = 200, **ctx) -> HTMLResponse:
    base = {
        "current_user": getattr(request.state, "user", None),
        "user": getattr(request.state, "user", None),
        "csrf_token": getattr(request.state, "csrf_token", ""),
        "cart_count": getattr(request.state, "cart_count", 0),
        "site": getattr(request.state, "site_settings", {}),
        "site_pages": getattr(request.state, "site_pages", []),
        "site_privacy_slug": getattr(request.state, "site_privacy_slug", None),
        "site_logo_url": getattr(request.state, "site_logo_url", None),
        "request": request,
    }
    base.update(ctx)
    return templates.TemplateResponse(
        request=request, name=template, context=base, status_code=status_code
    )


def csrf_protect(request: Request, csrf_token: Annotated[str, Form()] = "") -> None:
    """Never rely on an HTMX header or Javascript for CSRF verification."""
    expected = getattr(request.state, "csrf_token", None)
    if (
        not expected
        or not csrf_token
        or not csrf_token.isascii()
        or not hmac.compare_digest(expected, csrf_token)
    ):
        raise HTTPException(
            status_code=403, detail="Неверный токен безопасности. Обновите страницу."
        )
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
        raise HTTPException(status_code=403, detail="Недопустимый источник запроса")


def require_user(request: Request) -> User:
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Необходимо войти в аккаунт")
    return user


def require_admin(user: Annotated[User, Depends(require_user)]) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Недостаточно прав")
    return user
