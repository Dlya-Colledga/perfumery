"""Admin overview, permission-aware navigation and global search."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, get_db
from app.dependencies import render, require_admin, templates
from app.models import Collection, MediaAsset, Order, OrderItem, Page, Product, ProductVariant, User
from app.services.permissions import ensure_permission, has_permission

router = APIRouter(
    prefix="/admin", tags=["administration overview"], dependencies=[Depends(require_admin)]
)
Db = Annotated[Session, Depends(get_db)]
LOCAL = ZoneInfo("Asia/Bishkek")
NAV_GROUPS = (
    ("", (("/admin", "Обзор", "dashboard", "◫"),)),
    (
        "Продажи",
        (
            ("/admin/orders", "Заказы", "orders", "▤"),
            ("/admin/customers", "Покупатели", "customers", "◎"),
            ("/admin/reviews", "Отзывы", "reviews", "☆"),
            ("/admin/promos", "Промокоды", "catalog", "%"),
        ),
    ),
    (
        "Каталог",
        (
            ("/admin/products", "Товары", "catalog", "◇"),
            ("/admin/inventory", "Склад", "inventory", "▦"),
            ("/admin/brands", "Бренды", "catalog", "B"),
            ("/admin/categories", "Категории", "catalog", "▥"),
            ("/admin/families", "Семейства", "catalog", "≈"),
            ("/admin/notes", "Ноты", "catalog", "♪"),
            ("/admin/catalog-csv", "Импорт / экспорт CSV", "imports", "⇄"),
        ),
    ),
    (
        "Контент",
        (
            ("/admin/media", "Медиатека", "media", "▧"),
            ("/admin/content", "Главная страница", "content", "⌂"),
            ("/admin/banners", "Баннеры", "content", "▣"),
            ("/admin/collections", "Коллекции", "content", "▦"),
            ("/admin/pages", "Страницы", "content", "▱"),
        ),
    ),
    (
        "Управление",
        (
            ("/admin/settings", "Настройки", "settings", "⚙"),
            ("/admin/staff", "Сотрудники", "staff", "♙"),
            ("/admin/audit", "Журнал", "audit", "≡"),
            ("/admin/backups", "Резервные копии", "backups", "↥"),
        ),
    ),
)


def _low_stock():
    return (
        ProductVariant.is_active.is_(True),
        ProductVariant.stock <= ProductVariant.low_stock_threshold,
        Product.is_active.is_(True),
        Product.status == "published",
    )


def _shell(request):
    user = request.state.user
    groups = [
        (
            title,
            [(url, label, icon) for url, label, perm, icon in items if has_permission(user, perm)],
        )
        for title, items in NAV_GROUPS
    ]
    groups = [(title, items) for title, items in groups if items]
    alerts = []
    with SessionLocal() as db:
        if has_permission(user, "orders"):
            count = db.scalar(select(func.count(Order.id)).where(Order.status == "pending"))
            if count:
                alerts.append(("/admin/orders?status=pending", "Ожидают подтверждения", count))
        if has_permission(user, "inventory"):
            count = db.scalar(
                select(func.count(ProductVariant.id))
                .join(Product)
                .where(*_low_stock(), ProductVariant.stock > 0)
            )
            if count:
                alerts.append(("/admin/inventory?status=low", "Низкие остатки", count))
            out = db.scalar(
                select(func.count(ProductVariant.id))
                .join(Product)
                .where(*_low_stock(), ProductVariant.stock == 0)
            )
            if out:
                alerts.append(("/admin/inventory?status=out", "Нет в наличии", out))
    path = request.url.path.rstrip("/")
    # CMS edits use /content/{kind}/... rather than the list aliases.
    for kind in ("banners", "collections", "pages"):
        if path.startswith(f"/admin/content/{kind}/"):
            path = f"/admin/{kind}"
            break
    active = next(
        (
            (url, label)
            for _, items in groups
            for url, label, _ in items
            if path == url or (url != "/admin" and path.startswith(url + "/"))
        ),
        ("/admin/search", "Поиск") if path == "/admin/search" else ("/admin", "Обзор"),
    )
    return {"groups": groups, "alerts": alerts, "active": active}


templates.env.globals["admin_shell"] = _shell


def _period(period: str, start: str, end: str):
    today = datetime.now(LOCAL).date()
    if period == "today":
        first, last = today, today
    elif period == "7days":
        first, last = today - timedelta(days=6), today
    elif period == "30days":
        first, last = today - timedelta(days=29), today
    elif period == "month":
        first, last = today.replace(day=1), today
    elif period == "custom":
        try:
            first, last = date.fromisoformat(start), date.fromisoformat(end)
        except ValueError as exc:
            raise HTTPException(400, "Укажите начальную и конечную даты") from exc
    else:
        raise HTTPException(400, "Неизвестный период")
    if last < first or (last - first).days > 365 or last >= date.max:
        raise HTTPException(400, "Выберите период до 366 дней с корректными датами")
    try:
        lower = datetime.combine(first, time.min, LOCAL).astimezone(UTC).replace(tzinfo=None)
        upper = (
            datetime.combine(last + timedelta(days=1), time.min, LOCAL)
            .astimezone(UTC)
            .replace(tzinfo=None)
        )
    except (OverflowError, ValueError) as exc:
        raise HTTPException(400, "Некорректные даты") from exc
    return first, last, lower, upper


@router.get("")
@router.get("/")
def dashboard(request: Request, db: Db, period: str = "7days", start: str = "", end: str = ""):
    user = request.state.user
    ensure_permission(user, "dashboard")
    first, last, lower, upper = _period(period, start, end)
    metrics = {}
    recent_orders, low_stock, top_products, sales_by_day = [], [], [], []
    if has_permission(user, "orders"):
        scope = (Order.created_at >= lower, Order.created_at < upper)
        delivered = (*scope, Order.status == "delivered")
        metrics["orders"] = db.scalar(select(func.count(Order.id)).where(*scope)) or 0
        revenue, count = db.execute(
            select(func.coalesce(func.sum(Order.total_tyiyn), 0), func.count(Order.id)).where(
                *delivered
            )
        ).one()
        metrics["revenue"] = revenue
        metrics["aov"] = (revenue + count // 2) // count if count else 0
        recent_orders = db.scalars(
            select(Order).where(*scope).order_by(Order.created_at.desc(), Order.id.desc()).limit(8)
        ).all()
        top_products = db.execute(
            select(OrderItem.product_name, func.sum(OrderItem.quantity))
            .join(Order)
            .where(*delivered)
            .group_by(OrderItem.product_name)
            .order_by(func.sum(OrderItem.quantity).desc(), OrderItem.product_name)
            .limit(5)
        ).all()
        local_day = func.date(Order.created_at, "+6 hours")
        totals = dict(
            db.execute(
                select(local_day, func.sum(Order.total_tyiyn)).where(*delivered).group_by(local_day)
            ).all()
        )
        sales_by_day = [
            (
                (first + timedelta(days=i)).isoformat(),
                totals.get((first + timedelta(days=i)).isoformat(), 0),
            )
            for i in range((last - first).days + 1)
        ]
    if has_permission(user, "customers"):
        metrics["customers"] = (
            db.scalar(
                select(func.count(User.id)).where(
                    User.role == "customer", User.created_at >= lower, User.created_at < upper
                )
            )
            or 0
        )
    if has_permission(user, "catalog"):
        metrics["products"] = (
            db.scalar(
                select(func.count(Product.id)).where(
                    Product.status == "published", Product.is_active.is_(True)
                )
            )
            or 0
        )
    if has_permission(user, "inventory"):
        metrics["low_stock"] = (
            db.scalar(select(func.count(ProductVariant.id)).join(Product).where(*_low_stock())) or 0
        )
        low_stock = db.scalars(
            select(ProductVariant)
            .join(Product)
            .where(*_low_stock())
            .order_by(ProductVariant.stock, ProductVariant.id)
            .limit(8)
        ).all()
    maximum = max((amount for _, amount in sales_by_day), default=0)
    # Round up to a whole som per grid interval; retain a useful zero-data scale.
    maximum = max(400, ((maximum + 399) // 400) * 400)
    bars = [(day, amount, amount * 100 // maximum) for day, amount in sales_by_day]
    return render(
        request,
        "admin/dashboard.html",
        period=period,
        start=first.isoformat(),
        end=last.isoformat(),
        metrics=metrics,
        recent_orders=recent_orders,
        low_stock=low_stock,
        top_products=top_products,
        sales_by_day=sales_by_day,
        bars=bars,
        chart_ticks=[maximum * n // 4 for n in range(4, -1, -1)],
    )


@router.get("/search")
def admin_search(request: Request, db: Db, q: str = ""):
    user = request.state.user
    ensure_permission(user, "dashboard")
    q = q.strip()[:100]
    results = []
    if q:
        pattern = (
            "%" + q.casefold().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        )

        def match(column):
            return func.unicode_lower(column).like(pattern, escape="\\")

        if has_permission(user, "catalog"):
            variants = select(ProductVariant.product_id).where(match(ProductVariant.sku))
            for item in db.scalars(
                select(Product)
                .where(or_(match(Product.name), match(Product.slug), Product.id.in_(variants)))
                .order_by(Product.name)
                .limit(20)
            ):
                results.append(("Товар", item.name, f"/admin/products/{item.id}/edit"))
        if has_permission(user, "orders"):
            conditions = [
                match(Order.order_number),
                match(Order.recipient_name),
                match(Order.customer_email),
            ]
            if q.isascii() and q.isdecimal() and len(q) <= 18:
                conditions.append(Order.id == int(q))
            for item in db.scalars(
                select(Order).where(or_(*conditions)).order_by(Order.created_at.desc()).limit(20)
            ):
                results.append(
                    (
                        "Заказ",
                        f"№ {item.order_number or item.id} · {item.recipient_name}",
                        f"/admin/orders/{item.id}",
                    )
                )
        if has_permission(user, "customers"):
            for item in db.scalars(
                select(User)
                .where(
                    User.role == "customer",
                    or_(match(User.email), match(User.first_name), match(User.last_name)),
                )
                .order_by(User.id)
                .limit(20)
            ):
                results.append(
                    (
                        "Покупатель",
                        f"{item.first_name} {item.last_name} · {item.email}",
                        f"/admin/customers/{item.id}",
                    )
                )
        if has_permission(user, "media"):
            for item in db.scalars(
                select(MediaAsset)
                .where(or_(match(MediaAsset.original_name), match(MediaAsset.alt_text)))
                .order_by(MediaAsset.id.desc())
                .limit(20)
            ):
                results.append(
                    (
                        "Медиа",
                        item.original_name,
                        "/admin/media?" + urlencode({"q": item.original_name}),
                    )
                )
        if has_permission(user, "content"):
            for model, field, kind, label in (
                (Page, Page.title, "pages", "Страница"),
                (Collection, Collection.name, "collections", "Коллекция"),
            ):
                for item in db.scalars(
                    select(model)
                    .where(or_(match(field), match(model.slug)))
                    .order_by(model.id)
                    .limit(20)
                ):
                    results.append(
                        (label, getattr(item, field.key), f"/admin/content/{kind}/{item.id}/edit")
                    )
    return render(request, "admin/search.html", q=q, results=results)
