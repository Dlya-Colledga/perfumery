"""Persistent cart, checkout, account orders, favorites and verified reviews."""

from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import ValidationError
from sqlalchemy import and_, select
from sqlalchemy.orm import Session, selectinload

from app.core.database import get_db
from app.core.security import random_token
from app.dependencies import csrf_protect, render, require_user
from app.models import (
    Favorite,
    Order,
    OrderItem,
    Product,
    ProductVariant,
    Review,
)
from app.schemas.forms import CheckoutInput
from app.services.content import public_product_conditions
from app.services.site_settings import delivery_methods, truth
from app.services.store import (
    ShopError,
    add_item,
    apply_promo,
    cart_for,
    checkout,
    complete_demo_payment,
    make_checkout_quote,
    set_item_quantity,
    summary,
    transition_order,
)

router = APIRouter(tags=["shop"])
Db = Annotated[Session, Depends(get_db)]


def _current_id(request: Request) -> int | None:
    user = getattr(request.state, "user", None)
    return user.id if user else None


def _current_cart(request: Request, db: Session, *, create: bool = False):
    return cart_for(db, _current_id(request), request.state.guest_token, create=create)


def _cart_page(request: Request, db: Session, error: str = "", status_code: int = 200):
    totals = summary(db, _current_cart(request, db))
    return render(
        request,
        "public/cart.html",
        status_code=status_code,
        cart=totals,
        items=totals["items"],
        subtotal=totals["subtotal"],
        discount=totals["discount"],
        total=totals["total"],
        promo=totals["promo"],
        error=error,
    )


@router.get("/cart")
def cart_page(request: Request, db: Db):
    return _cart_page(request, db)


def _get_variant_id(db: Session, variant_id: int | None, product_id: int | None) -> int:
    if variant_id:
        return variant_id
    if product_id:
        variant = db.scalar(
            select(ProductVariant)
            .where(ProductVariant.product_id == product_id, ProductVariant.is_active.is_(True))
            .order_by(ProductVariant.volume_ml)
        )
        if variant:
            return variant.id
    raise ShopError("Выберите объём флакона")


@router.post("/cart/add", dependencies=[Depends(csrf_protect)])
def cart_add(
    request: Request,
    db: Db,
    quantity: Annotated[int, Form()] = 1,
    variant_id: Annotated[int | None, Form()] = None,
    product_id: Annotated[int | None, Form()] = None,
):
    try:
        variant_id = _get_variant_id(db, variant_id, product_id)
        add_item(db, _current_cart(request, db, create=True), variant_id, quantity)
        db.commit()
    except ShopError as exc:
        db.rollback()
        return _cart_page(request, db, str(exc), status_code=400)
    return RedirectResponse("/cart", status_code=303)


@router.post("/cart/update", dependencies=[Depends(csrf_protect)])
def cart_update(
    request: Request,
    db: Db,
    quantity: Annotated[int, Form()],
    variant_id: Annotated[int | None, Form()] = None,
    product_id: Annotated[int | None, Form()] = None,
):
    try:
        cart = _current_cart(request, db)
        if cart is None:
            raise ShopError("Корзина пуста")
        set_item_quantity(db, cart, _get_variant_id(db, variant_id, product_id), quantity)
        db.commit()
    except ShopError as exc:
        db.rollback()
        return _cart_page(request, db, str(exc), status_code=400)
    return RedirectResponse("/cart", status_code=303)


@router.post("/cart/remove", dependencies=[Depends(csrf_protect)])
def cart_remove(
    request: Request,
    db: Db,
    variant_id: Annotated[int | None, Form()] = None,
    product_id: Annotated[int | None, Form()] = None,
):
    try:
        cart = _current_cart(request, db)
        if cart:
            set_item_quantity(db, cart, _get_variant_id(db, variant_id, product_id), 0)
            db.commit()
    except ShopError as exc:
        db.rollback()
        return _cart_page(request, db, str(exc), status_code=400)
    return RedirectResponse("/cart", status_code=303)


@router.post("/cart/promo", dependencies=[Depends(csrf_protect)])
def cart_promo(request: Request, db: Db, code: Annotated[str, Form()] = ""):
    cart = _current_cart(request, db, create=True)
    try:
        if code.strip():
            apply_promo(db, cart, code)
        else:
            cart.promo_code_id = None
        db.commit()
    except ShopError as exc:
        db.rollback()
        return _cart_page(request, db, str(exc), status_code=400)
    return RedirectResponse("/cart", status_code=303)


@router.get("/checkout")
def checkout_page(request: Request, db: Db):
    if _current_id(request) is None:
        return RedirectResponse("/auth/login?next=/checkout", status_code=303)
    return _checkout_view(request, db)


def _checkout_view(
    request: Request,
    db: Session,
    *,
    error: str = "",
    status_code: int = 200,
    idempotency_key: str = "",
    form: dict | None = None,
):
    cart = _current_cart(request, db)
    totals = summary(db, cart)
    available_delivery = delivery_methods(db, totals["total"])
    available_payment = {
        "cash": truth(db, "payment.cash_enabled"),
        "demo_online": truth(db, "payment.demo_enabled"),
    }
    if not totals["items"] and not error:
        return RedirectResponse("/cart", status_code=303)
    return render(
        request,
        "public/checkout.html",
        status_code=status_code,
        checkout=totals,
        cart=totals,
        totals=totals,
        items=totals["items"],
        subtotal=totals["subtotal"],
        discount=totals["discount"],
        total=totals["total"],
        delivery_options=available_delivery,
        payment_options=available_payment,
        idempotency_key=idempotency_key or random_token(),
        checkout_quote=(
            make_checkout_quote(_current_id(request), cart, totals)
            if cart and _current_id(request) is not None
            else ""
        ),
        error=error,
        form=form or {},
    )


@router.post("/checkout", dependencies=[Depends(csrf_protect)])
def place_order(
    request: Request,
    db: Db,
    recipient_name: Annotated[str, Form()] = "",
    phone: Annotated[str, Form()] = "",
    city: Annotated[str, Form()] = "Бишкек",
    address: Annotated[str, Form()] = "",
    delivery_method: Annotated[str, Form()] = "courier",
    payment_method: Annotated[str, Form()] = "cash",
    comment: Annotated[str, Form()] = "",
    promo_code: Annotated[str, Form()] = "",
    idempotency_key: Annotated[str, Form()] = "",
    checkout_quote: Annotated[str, Form()] = "",
    first_name: Annotated[str, Form()] = "",
    last_name: Annotated[str, Form()] = "",
):
    user = require_user(request)
    if not recipient_name and first_name:
        recipient_name = f"{first_name} {last_name}".strip()

    def fail(message: str):
        return _checkout_view(
            request,
            db,
            error=message,
            status_code=400,
            idempotency_key=idempotency_key,
            form=dict(
                recipient_name=recipient_name,
                phone=phone,
                city=city,
                address=address,
                comment=comment,
            ),
        )

    if payment_method == "bank_transfer":
        payment_method = "demo_online"
    try:
        payload = CheckoutInput.model_validate(
            dict(
                recipient_name=recipient_name,
                phone=phone,
                city=city,
                address=address,
                delivery_method=delivery_method,
                payment_method=payment_method,
                comment=comment,
            )
        )
    except ValidationError as exc:
        return fail(". ".join(issue["msg"] for issue in exc.errors(include_input=False)))
    if not 16 <= len(idempotency_key) <= 128 or not idempotency_key.isascii():
        # A standard browser POST needs the stable token from the checkout form.
        return fail("Обновите страницу оформления заказа")
    if not checkout_quote or len(checkout_quote) > 512:
        return fail("Подтверждение суммы устарело, проверьте заказ ещё раз")
    if promo_code.strip():
        try:
            cart = _current_cart(request, db, create=True)
            apply_promo(db, cart, promo_code)
            db.commit()
        except ShopError as exc:
            db.rollback()
            return fail(str(exc))
    try:
        order = checkout(
            user_id=user.id,
            guest_token=request.state.guest_token,
            idempotency_key=idempotency_key,
            recipient_name=payload.recipient_name,
            phone=payload.phone,
            city=payload.city,
            address=payload.address or "Самовывоз",
            delivery_method=payload.delivery_method,
            payment_method=payload.payment_method,
            comment=payload.comment,
            checkout_quote=checkout_quote,
        )
    except ShopError as exc:
        return fail(str(exc))
    return RedirectResponse(f"/orders/{order.id}", status_code=303)


@router.get("/orders")
def order_history_page(request: Request, db: Db):
    if _current_id(request) is None:
        return RedirectResponse("/auth/login?next=/orders", status_code=303)
    orders = db.scalars(
        select(Order).where(Order.user_id == _current_id(request)).order_by(Order.created_at.desc())
    ).all()
    return render(request, "public/orders.html", orders=orders)


@router.get("/orders/{order_id}")
def order_detail(request: Request, db: Db, order_id: int):
    user = require_user(request)
    order = db.scalar(
        select(Order)
        .where(Order.id == order_id, Order.user_id == user.id)
        .options(
            selectinload(Order.items)
            .selectinload(OrderItem.variant)
            .selectinload(ProductVariant.product)
            .selectinload(Product.images),
            selectinload(Order.history),
        )
    )
    if order is None:
        raise HTTPException(status_code=404, detail="Заказ не найден")
    return render(
        request,
        "public/order.html",
        order=order,
        items=order.items,
        history=order.history,
    )


@router.post("/orders/{order_id}/cancel", dependencies=[Depends(csrf_protect)])
def order_cancel(request: Request, db: Db, order_id: int):
    user = require_user(request)
    try:
        transition_order(db, order_id, "cancelled", user.id)
    except ShopError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return RedirectResponse(f"/orders/{order_id}", status_code=303)


@router.post("/orders/{order_id}/demo-pay", dependencies=[Depends(csrf_protect)])
def demo_payment(request: Request, db: Db, order_id: int):
    user = require_user(request)
    try:
        complete_demo_payment(order_id, user.id)
    except ShopError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return RedirectResponse(f"/orders/{order_id}", status_code=303)


@router.get("/profile")
def profile(request: Request, db: Db):
    if _current_id(request) is None:
        return RedirectResponse("/auth/login?next=/profile", status_code=303)
    user = require_user(request)
    orders = db.scalars(
        select(Order).where(Order.user_id == user.id).order_by(Order.created_at.desc())
    ).all()
    favorites = db.scalars(
        select(Favorite)
        .where(
            Favorite.user_id == user.id, Favorite.product.has(and_(*public_product_conditions()))
        )
        .options(selectinload(Favorite.product))
    ).all()
    return render(request, "public/profile.html", orders=orders, favorites=favorites)


@router.get("/favorites")
def favorite_page(request: Request, db: Db):
    if _current_id(request) is None:
        return RedirectResponse("/auth/login?next=/favorites", status_code=303)
    favorites = db.scalars(
        select(Favorite)
        .where(
            Favorite.user_id == _current_id(request),
            Favorite.product.has(and_(*public_product_conditions())),
        )
        .options(selectinload(Favorite.product).selectinload(Product.variants))
    ).all()
    return render(
        request,
        "public/favorites.html",
        favorites=favorites,
        products=[item.product for item in favorites],
    )


@router.post("/favorites/toggle", dependencies=[Depends(csrf_protect)])
def favorite_toggle(request: Request, db: Db, product_id: Annotated[int, Form()]):
    if _current_id(request) is None:
        return RedirectResponse("/auth/login?next=/favorites", status_code=303)
    current = db.get(Favorite, (_current_id(request), product_id))
    if current:
        db.delete(current)
    else:
        product = db.scalar(
            select(Product.id).where(Product.id == product_id, *public_product_conditions())
        )
        if product is None:
            raise HTTPException(status_code=404, detail="Аромат не найден")
        db.add(Favorite(user_id=_current_id(request), product_id=product_id))
    db.commit()
    referer = request.headers.get("referer", "")
    back = "/favorites"
    if referer:
        origin = urlsplit(str(request.base_url))
        target = urlsplit(referer)
        path = target.path or "/"
        if (
            target.scheme == origin.scheme
            and target.netloc == origin.netloc
            and path.startswith("/")
            and not path.startswith("//")
            and "\\" not in path
            and all(ord(char) >= 32 for char in path + target.query)
        ):
            back = path + (f"?{target.query}" if target.query else "")
    return RedirectResponse(back, status_code=303)


@router.post("/reviews", dependencies=[Depends(csrf_protect)])
@router.post("/reviews/add", dependencies=[Depends(csrf_protect)])
def review_submit(
    request: Request,
    db: Db,
    product_id: Annotated[int, Form()],
    rating: Annotated[int, Form()],
    text: Annotated[str, Form()],
):
    user = require_user(request)
    if rating not in range(1, 6) or not 10 <= len(text.strip()) <= 2000:
        raise HTTPException(
            status_code=400, detail="Оценка от 1 до 5 и текст от 10 до 2000 символов"
        )
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Аромат не найден")
    purchased = db.scalar(
        select(OrderItem.id)
        .join(Order, Order.id == OrderItem.order_id)
        .join(ProductVariant, ProductVariant.id == OrderItem.variant_id)
        .where(
            Order.user_id == user.id,
            Order.status == "delivered",
            ProductVariant.product_id == product_id,
        )
        .limit(1)
    )
    if purchased is None:
        raise HTTPException(status_code=403, detail="Отзывы доступны после получения покупки")
    review = db.scalar(
        select(Review).where(Review.user_id == user.id, Review.product_id == product_id)
    )
    if review:
        review.rating = rating
        review.text = text.strip()
        review.is_approved = False
        review.moderation_status = "pending"
    else:
        db.add(
            Review(
                user_id=user.id,
                product_id=product_id,
                rating=rating,
                text=text.strip(),
                is_approved=False,
                moderation_status="pending",
            )
        )
    db.commit()
    return RedirectResponse(f"/product/{product.slug}?review=pending", status_code=303)
