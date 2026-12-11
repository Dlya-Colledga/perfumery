"""Seller-oriented stock, order, customer and review workflows."""

from datetime import date, datetime, time, timedelta
from math import ceil
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.database import get_db
from app.dependencies import csrf_protect, render, require_admin
from app.models import (
    Order,
    OrderItem,
    Product,
    ProductVariant,
    Review,
    StockMovement,
    User,
)
from app.models import (
    Session as LoginSession,
)
from app.routers.admin_query import FilterId, PageNumber, ReviewRating
from app.services.audit import audit
from app.services.inventory import InventoryError, adjust_inventory
from app.services.permissions import ensure_permission
from app.services.store import STATUS_TRANSITIONS, ShopError, transition_order

router = APIRouter(
    prefix="/admin", dependencies=[Depends(require_admin)], tags=["sales administration"]
)
Db = Annotated[Session, Depends(get_db)]
NAV = [
    ("/admin", "Обзор"),
    ("/admin/products", "Товары"),
    ("/admin/inventory", "Склад"),
    ("/admin/orders", "Заказы"),
    ("/admin/customers", "Покупатели"),
    ("/admin/reviews", "Отзывы"),
    ("/admin/media", "Медиатека"),
]


def _pager(stmt, db: Session, page: int, *, size: int = 25):
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    pages = max(1, ceil(total / size))
    page = min(max(1, page), pages)
    return total, page, pages, stmt.offset((page - 1) * size).limit(size)


@router.get("/inventory")
def inventory(
    request: Request,
    db: Db,
    q: str = "",
    status: str = "",
    product_id: FilterId = None,
    page: PageNumber = 1,
):
    ensure_permission(request.state.user, "inventory")
    stmt = select(ProductVariant).join(Product, Product.id == ProductVariant.product_id)
    status = status if status in {"available", "low", "out", "archived"} else ""
    if q.strip():
        pattern = f"%{q.strip().casefold()[:100]}%"
        stmt = stmt.where(
            or_(
                func.unicode_lower(Product.name).like(pattern),
                func.unicode_lower(ProductVariant.sku).like(pattern),
            )
        )
    if product_id:
        stmt = stmt.where(ProductVariant.product_id == product_id)
    if status == "available":
        stmt = stmt.where(ProductVariant.stock > ProductVariant.low_stock_threshold)
    elif status == "low":
        stmt = stmt.where(
            ProductVariant.stock > 0,
            ProductVariant.stock <= ProductVariant.low_stock_threshold,
        )
    elif status == "out":
        stmt = stmt.where(ProductVariant.stock == 0)
    elif status == "archived":
        stmt = stmt.where(ProductVariant.is_active.is_(False))
    total, page, pages, stmt = _pager(
        stmt.order_by(Product.name, ProductVariant.volume_ml), db, page
    )
    variants = db.scalars(stmt.options(selectinload(ProductVariant.product))).all()
    last = {
        item.variant_id: item.created_at
        for item in db.scalars(
            select(StockMovement)
            .where(StockMovement.variant_id.in_([variant.id for variant in variants]))
            .order_by(StockMovement.created_at)
        )
    }
    return render(
        request,
        "admin/inventory/list.html",
        nav=NAV,
        variants=variants,
        last=last,
        total=total,
        page=page,
        pages=pages,
        status=status,
        q=q,
        product_id=product_id,
    )


@router.get("/inventory/{variant_id}")
def inventory_item(request: Request, db: Db, variant_id: int, page: PageNumber = 1):
    ensure_permission(request.state.user, "inventory")
    variant = db.get(ProductVariant, variant_id)
    if variant is None:
        raise HTTPException(404, "SKU отсутствует")
    stmt = select(StockMovement).where(StockMovement.variant_id == variant_id)
    _, page, pages, stmt = _pager(stmt.order_by(StockMovement.created_at.desc()), db, page)
    return render(
        request,
        "admin/inventory/variant.html",
        nav=NAV,
        variant=variant,
        movements=db.scalars(stmt).all(),
        page=page,
        pages=pages,
    )


@router.post("/inventory/{variant_id}/adjust", dependencies=[Depends(csrf_protect)])
async def adjust_stock(request: Request, db: Db, variant_id: int):
    ensure_permission(request.state.user, "inventory")
    form = await request.form()
    try:
        amount = int(str(form.get("amount", "")))
        adjust_inventory(
            variant_id,
            operation=str(form.get("operation", "")),
            amount=amount,
            reason=str(form.get("reason", "")).strip(),
            actor_id=request.state.user.id,
        )
    except (ValueError, InventoryError) as exc:
        return render(
            request,
            "admin/inventory/variant.html",
            status_code=400,
            nav=NAV,
            variant=db.get(ProductVariant, variant_id),
            movements=db.scalars(
                select(StockMovement)
                .where(StockMovement.variant_id == variant_id)
                .order_by(StockMovement.created_at.desc())
                .limit(100)
            ).all(),
            page=1,
            pages=1,
            error=str(exc),
        )
    return RedirectResponse(f"/admin/inventory/{variant_id}?saved=1", status_code=303)


def _date_bounds(start: str, end: str) -> tuple[datetime | None, datetime | None]:
    try:
        after = datetime.combine(date.fromisoformat(start), time.min) if start else None
        before = (
            datetime.combine(date.fromisoformat(end), time.min) + timedelta(days=1) if end else None
        )
    except (ValueError, OverflowError) as exc:
        raise HTTPException(400, "Некорректный диапазон дат") from exc
    if after and before and before <= after:
        raise HTTPException(400, "Окончание периода должно быть позже начала")
    return after, before


@router.get("/orders")
def orders_list(
    request: Request,
    db: Db,
    status: str = "",
    payment: str = "",
    q: str = "",
    date_from: str = "",
    date_to: str = "",
    sort: str = "newest",
    page: PageNumber = 1,
):
    ensure_permission(request.state.user, "orders")
    stmt = select(Order)
    if status:
        if status not in STATUS_TRANSITIONS:
            raise HTTPException(400, "Неверный статус")
        stmt = stmt.where(Order.status == status)
    if payment:
        if payment not in {"demo_pending", "demo_paid", "cash_on_delivery"}:
            raise HTTPException(400, "Неверный статус оплаты")
        stmt = stmt.where(Order.payment_status == payment)
    if q.strip():
        pattern = f"%{q.casefold().strip()[:80]}%"
        stmt = stmt.where(
            or_(
                func.unicode_lower(Order.order_number).like(pattern),
                func.unicode_lower(Order.recipient_name).like(pattern),
                func.unicode_lower(Order.customer_email).like(pattern),
            )
        )
    after, before = _date_bounds(date_from, date_to)
    if after:
        stmt = stmt.where(Order.created_at >= after)
    if before:
        stmt = stmt.where(Order.created_at < before)
    ordering = {
        "newest": Order.created_at.desc(),
        "oldest": Order.created_at.asc(),
        "amount_desc": Order.total_tyiyn.desc(),
        "amount_asc": Order.total_tyiyn.asc(),
    }
    sort = sort if sort in ordering else "newest"
    stmt = stmt.order_by(ordering[sort], Order.id.desc())
    total, page, pages, stmt = _pager(stmt, db, page)
    orders = db.scalars(stmt).all()
    return render(
        request,
        "admin/orders.html",
        nav=NAV,
        orders=orders,
        q=q,
        status=status,
        payment=payment,
        date_from=date_from,
        date_to=date_to,
        sort=sort,
        page=page,
        pages=pages,
        total=total,
    )


@router.get("/orders/{order_id}")
def order_detail(request: Request, db: Db, order_id: int):
    ensure_permission(request.state.user, "orders")
    order = db.scalar(
        select(Order)
        .where(Order.id == order_id)
        .options(
            selectinload(Order.items)
            .selectinload(OrderItem.variant)
            .selectinload(ProductVariant.product),
            selectinload(Order.history),
        )
    )
    if order is None:
        raise HTTPException(404, "Заказ не найден")
    return render(
        request,
        "admin/order.html",
        nav=NAV,
        order=order,
        transitions=sorted(STATUS_TRANSITIONS[order.status]),
    )


@router.post("/orders/{order_id}/status", dependencies=[Depends(csrf_protect)])
async def order_status(request: Request, db: Db, order_id: int):
    ensure_permission(request.state.user, "orders")
    form = await request.form()
    target = str(form.get("status", ""))
    try:
        transition_order(db, order_id, target, request.state.user.id, is_admin=True)
    except ShopError as exc:
        raise HTTPException(409, str(exc)) from exc
    return RedirectResponse(f"/admin/orders/{order_id}", status_code=303)


@router.post("/orders/{order_id}/notes", dependencies=[Depends(csrf_protect)])
async def order_internal_notes(request: Request, db: Db, order_id: int):
    ensure_permission(request.state.user, "orders")
    order = db.get(Order, order_id)
    if not order:
        raise HTTPException(404, "Заказ отсутствует")
    form = await request.form()
    old = order.admin_notes or ""
    order.admin_notes = str(form.get("notes", "")).strip()[:5000]
    audit(
        db,
        actor_id=request.state.user.id,
        action="orders.note",
        entity_type="order",
        entity_id=order.id,
        summary=f"Обновлён внутренний комментарий заказа {order.order_number or order.id}",
        old_values={"length": len(old)},
        new_values={"length": len(order.admin_notes)},
    )
    db.commit()
    return RedirectResponse(f"/admin/orders/{order_id}#notes", status_code=303)


@router.get("/customers")
def customers_list(request: Request, db: Db, q: str = "", status: str = "", page: PageNumber = 1):
    ensure_permission(request.state.user, "customers")
    stmt = select(User).where(User.role == "customer")
    status = status if status in {"active", "blocked"} else ""
    if q.strip():
        pattern = f"%{q.casefold().strip()[:100]}%"
        stmt = stmt.where(
            or_(
                func.unicode_lower(User.email).like(pattern),
                func.unicode_lower(User.first_name).like(pattern),
                func.unicode_lower(User.last_name).like(pattern),
            )
        )
    if status == "active":
        stmt = stmt.where(User.is_active.is_(True))
    elif status == "blocked":
        stmt = stmt.where(User.is_active.is_(False))
    total, page, pages, stmt = _pager(stmt.order_by(User.created_at.desc()), db, page)
    customers = db.scalars(stmt).all()
    return render(
        request,
        "admin/customers/list.html",
        nav=NAV,
        customers=customers,
        q=q,
        status=status,
        page=page,
        pages=pages,
        total=total,
    )


@router.get("/customers/{customer_id}")
def customer_detail(request: Request, db: Db, customer_id: int):
    ensure_permission(request.state.user, "customers")
    customer = db.get(User, customer_id)
    if customer is None or customer.role != "customer":
        raise HTTPException(404, "Покупатель не найден")
    orders = db.scalars(
        select(Order).where(Order.user_id == customer.id).order_by(Order.created_at.desc())
    ).all()
    reviews = db.scalars(
        select(Review)
        .where(Review.user_id == customer.id, Review.is_approved.is_(True))
        .order_by(Review.created_at.desc())
    ).all()
    completed = [order for order in orders if order.status == "delivered"]
    return render(
        request,
        "admin/customers/detail.html",
        nav=NAV,
        customer=customer,
        orders=orders,
        reviews=reviews,
        completed_count=len(completed),
        completed_total=sum(order.total_tyiyn for order in completed),
    )


@router.post("/customers/{customer_id}/status", dependencies=[Depends(csrf_protect)])
async def customer_status(request: Request, db: Db, customer_id: int):
    ensure_permission(request.state.user, "customers")
    customer = db.get(User, customer_id)
    if customer is None or customer.role != "customer":
        raise HTTPException(404, "Покупатель не найден")
    status = str((await request.form()).get("status", ""))
    if status not in {"block", "unblock"}:
        raise HTTPException(400, "Некорректное действие")
    previous = customer.is_active
    customer.is_active = status == "unblock"
    if status == "block":
        for login_session in db.scalars(
            select(LoginSession).where(LoginSession.user_id == customer.id)
        ):
            db.delete(login_session)
    audit(
        db,
        actor_id=request.state.user.id,
        action=f"customers.{status}",
        entity_type="user",
        entity_id=customer.id,
        summary="Изменён доступ покупателя",
        old_values={"active": previous},
        new_values={"active": customer.is_active},
    )
    db.commit()
    return RedirectResponse(f"/admin/customers/{customer_id}", status_code=303)


@router.get("/reviews")
def reviews_queue(
    request: Request,
    db: Db,
    status: str = "pending",
    rating: ReviewRating = 0,
    product_id: FilterId = None,
    page: PageNumber = 1,
):
    ensure_permission(request.state.user, "reviews")
    stmt = select(Review)
    status = status if status in {"pending", "published", "hidden"} else ""
    if status in {"pending", "published", "hidden"}:
        stmt = stmt.where(Review.moderation_status == status)
    if rating in range(1, 6):
        stmt = stmt.where(Review.rating == rating)
    if product_id:
        stmt = stmt.where(Review.product_id == product_id)
    total, page, pages, stmt = _pager(
        stmt.order_by(Review.created_at.desc()),
        db,
        page,
    )
    reviews = db.scalars(
        stmt.options(selectinload(Review.product), selectinload(Review.user))
    ).all()
    return render(
        request,
        "admin/reviews/list.html",
        nav=NAV,
        reviews=reviews,
        q="",
        status=status,
        rating=rating,
        product_id=product_id,
        page=page,
        pages=pages,
        total=total,
    )


@router.post("/reviews/moderate", dependencies=[Depends(csrf_protect)])
async def moderate_reviews(request: Request, db: Db):
    ensure_permission(request.state.user, "reviews")
    form = await request.form()
    target = str(form.get("status", ""))
    if target not in {"published", "hidden", "pending"}:
        raise HTTPException(400, "Неверный статус модерации")
    try:
        ids = sorted({int(value) for value in form.getlist("review_id")})
    except ValueError as exc:
        raise HTTPException(400, "Некорректный отзыв") from exc
    if not ids or len(ids) > 100:
        raise HTTPException(400, "Выберите от одного до ста отзывов")
    rows = db.scalars(select(Review).where(Review.id.in_(ids))).all()
    if len(rows) != len(ids):
        raise HTTPException(404, "Один из отзывов отсутствует")
    for review in rows:
        old_status = review.moderation_status
        review.moderation_status = target
        review.is_approved = target == "published"
        audit(
            db,
            actor_id=request.state.user.id,
            action="reviews.moderate",
            entity_type="review",
            entity_id=review.id,
            summary=f"Модерация отзыва: {old_status} → {target}",
            old_values={"status": old_status},
            new_values={"status": target},
        )
    db.commit()
    return RedirectResponse(f"/admin/reviews?status={target}", status_code=303)
