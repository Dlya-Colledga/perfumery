"""Cart pricing and inventory-safe order state changes.

All prices are fetched from the database, in integer Kyrgyz tyiyn.
"""

import hashlib
import hmac
import time
from datetime import UTC, datetime

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, selectinload

from app.core.database import SessionLocal
from app.core.security import secret_key
from app.models import (
    Cart,
    CartItem,
    Order,
    OrderItem,
    OrderStatusHistory,
    Product,
    ProductVariant,
    PromoCode,
    PromoCodeUsage,
    User,
)
from app.services.content import public_product_conditions
from app.services.inventory import change_stock
from app.services.site_settings import get_delivery_fee, truth


class ShopError(ValueError):
    """A business rule blocked the action."""


def _available_for_sale(db: Session, variant: ProductVariant | None) -> bool:
    """Apply the same publication rules as the storefront at purchase time.

    The check is repeated at checkout under BEGIN IMMEDIATE because a product,
    brand or category may have been archived after entering the cart.
    """
    if not variant or not variant.is_active:
        return False
    return (
        db.scalar(
            select(Product.id).where(
                Product.id == variant.product_id,
                *public_product_conditions(),
            )
        )
        is not None
    )


STATUS_TRANSITIONS = {
    "pending": {"confirmed", "cancelled"},
    "confirmed": {"processing", "cancelled"},
    "processing": {"shipped", "cancelled"},
    "shipped": {"delivered"},
    "delivered": set(),
    "cancelled": set(),
}


def cart_for(
    db: Session, user_id: int | None, guest_token: str | None, *, create: bool = True
) -> Cart | None:
    statement = select(Cart).options(selectinload(Cart.items))
    if user_id is not None:
        statement = statement.where(Cart.user_id == user_id)
    elif guest_token:
        statement = statement.where(Cart.guest_token == guest_token)
    else:
        return None
    cart = db.scalar(statement)
    if cart is None and create:
        cart = Cart(user_id=user_id, guest_token=guest_token if user_id is None else None)
        db.add(cart)
        db.flush()
    return cart


def merge_guest_cart(db: Session, user_id: int, guest_token: str | None) -> None:
    if not guest_token:
        return
    guest = db.scalar(select(Cart).where(Cart.guest_token == guest_token))
    if not guest:
        return
    registered = cart_for(db, user_id, None)
    for line in list(guest.items):
        variant = db.get(ProductVariant, line.variant_id)
        if not _available_for_sale(db, variant):
            continue
        existing = next(
            (item for item in registered.items if item.variant_id == line.variant_id), None
        )
        available = min(variant.stock, 99)
        if existing is None and available > 0:
            db.add(
                CartItem(
                    cart_id=registered.id,
                    variant_id=line.variant_id,
                    quantity=min(line.quantity, available),
                )
            )
        elif existing:
            existing.quantity = min(existing.quantity + line.quantity, available)
    if registered.promo_code_id is None:
        registered.promo_code_id = guest.promo_code_id
    db.delete(guest)
    db.flush()


def add_item(db: Session, cart: Cart, variant_id: int, quantity: int) -> None:
    if not 1 <= quantity <= 99:
        raise ShopError("Количество должно быть от 1 до 99")
    variant = db.get(ProductVariant, variant_id)
    if not _available_for_sale(db, variant):
        raise ShopError("Этот вариант больше не продаётся")
    line = db.scalar(
        select(CartItem).where(CartItem.cart_id == cart.id, CartItem.variant_id == variant_id)
    )
    proposed = quantity + (line.quantity if line else 0)
    if proposed > variant.stock:
        raise ShopError(f"В наличии только {variant.stock} шт.")
    if line:
        line.quantity = proposed
    else:
        db.add(CartItem(cart_id=cart.id, variant_id=variant_id, quantity=proposed))
    db.flush()


def set_item_quantity(db: Session, cart: Cart, variant_id: int, quantity: int) -> None:
    line = db.scalar(
        select(CartItem).where(CartItem.cart_id == cart.id, CartItem.variant_id == variant_id)
    )
    if line is None:
        raise ShopError("Позиция отсутствует в корзине")
    if quantity <= 0:
        db.delete(line)
        db.flush()
        return
    if quantity > 99:
        raise ShopError("Максимальное количество — 99")
    variant = db.get(ProductVariant, variant_id)
    if not _available_for_sale(db, variant) or quantity > variant.stock:
        raise ShopError("На складе недостаточно товара")
    line.quantity = quantity
    db.flush()


def cart_lines(db: Session, cart: Cart | None) -> list[dict]:
    if cart is None:
        return []
    lines = db.scalars(
        select(CartItem)
        .where(CartItem.cart_id == cart.id)
        .options(
            selectinload(CartItem.variant)
            .selectinload(ProductVariant.product)
            .options(selectinload(Product.brand), selectinload(Product.images)),
        )
        .order_by(CartItem.id)
    ).all()
    return [
        {
            "variant": line.variant,
            "product": line.variant.product,
            "quantity": line.quantity,
            "line_total": line.quantity * line.variant.price_tyiyn,
            "item": line,
        }
        for line in lines
    ]


def validate_promo(
    db: Session, code: str, subtotal: int, *, user_id: int | None = None
) -> PromoCode:
    promo = db.scalar(select(PromoCode).where(func.upper(PromoCode.code) == code.strip().upper()))
    if promo is None or not promo.is_active:
        raise ShopError("Промокод не найден или недействителен")
    if (
        promo.discount_type not in {"percent", "fixed"}
        or promo.discount_value <= 0
        or (promo.discount_type == "percent" and promo.discount_value > 100)
        or (promo.max_discount_tyiyn is not None and promo.max_discount_tyiyn < 0)
    ):
        raise ShopError("Некорректные условия промокода")
    if promo.expires_at and promo.expires_at <= datetime.now(UTC).replace(tzinfo=None):
        raise ShopError("Срок действия промокода истёк")
    if promo.starts_at and promo.starts_at > datetime.now(UTC).replace(tzinfo=None):
        raise ShopError("Промокод ещё не активен")
    if promo.usage_limit is not None and promo.used_count >= promo.usage_limit:
        raise ShopError("Лимит использования промокода исчерпан")
    if subtotal < promo.min_subtotal_tyiyn:
        raise ShopError("Для промокода недостаточная сумма заказа")
    if user_id is not None:
        used = (
            db.scalar(
                select(func.count(PromoCodeUsage.id)).where(
                    PromoCodeUsage.promo_code_id == promo.id, PromoCodeUsage.user_id == user_id
                )
            )
            or 0
        )
        if used >= promo.per_user_limit:
            raise ShopError("Вы уже использовали этот промокод")
    return promo


def summary(db: Session, cart: Cart | None, *, strict_promo: bool = False) -> dict:
    lines = cart_lines(db, cart)
    subtotal = sum(line["line_total"] for line in lines)
    discount = 0
    promo = None
    if cart and cart.promo_code_id:
        try:
            promo = validate_promo(
                db,
                db.get(PromoCode, cart.promo_code_id).code,
                subtotal,
                user_id=cart.user_id,
            )
        except (ShopError, AttributeError):
            if strict_promo:
                raise
            promo = None
        if promo:
            discount = (
                subtotal * promo.discount_value // 100
                if promo.discount_type == "percent"
                else min(subtotal, promo.discount_value)
            )
            if promo.max_discount_tyiyn is not None:
                discount = min(discount, promo.max_discount_tyiyn)
    return {
        "items": lines,
        "subtotal": subtotal,
        "discount": discount,
        "total": subtotal - discount,
        "promo": promo,
    }


def _checkout_items_digest(totals: dict) -> str:
    """Bind the actual SKU choices and counts, including same-price substitutions."""
    rows = sorted(
        (
            line["variant"].id,
            line["quantity"],
            line["variant"].price_tyiyn,
        )
        for line in totals["items"]
    )
    raw = ";".join(f"{variant_id}:{quantity}:{price}" for variant_id, quantity, price in rows)
    return hashlib.sha256(raw.encode()).hexdigest()


def make_checkout_quote(user_id: int, cart: Cart, totals: dict) -> str:
    """Time-limited HMAC of what the visitor actually saw on the checkout page."""
    expires = int(time.time()) + 30 * 60
    data = ".".join(
        str(value)
        for value in (
            user_id,
            cart.id,
            totals["subtotal"],
            totals["discount"],
            totals["total"],
            cart.promo_code_id or 0,
            expires,
            _checkout_items_digest(totals),
        )
    )
    signature = hmac.new(secret_key(), data.encode(), hashlib.sha256).hexdigest()
    return f"{data}.{signature}"


def verify_checkout_quote(quote: str, user_id: int, cart: Cart, totals: dict) -> None:
    """The browser never supplies a price; it only proves which quote was shown."""
    try:
        if not quote.isascii():
            raise ValueError("Invalid quote encoding")
        pieces = quote.split(".")
        if len(pieces) != 9:
            raise ValueError("Invalid quote structure")
        original, received_hmac = ".".join(pieces[:8]), pieces[8]
        expected_hmac = hmac.new(secret_key(), original.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(received_hmac, expected_hmac):
            raise ValueError("Invalid quote signature")
        observed = tuple(int(part) for part in pieces[:7])
    except ValueError as exc:
        raise ShopError("Подтверждение суммы устарело, проверьте заказ ещё раз") from exc
    actual = (
        user_id,
        cart.id,
        totals["subtotal"],
        totals["discount"],
        totals["total"],
        cart.promo_code_id or 0,
    )
    if (
        observed[:6] != actual
        or observed[6] < int(time.time())
        or not hmac.compare_digest(pieces[7], _checkout_items_digest(totals))
    ):
        raise ShopError("Состав заказа, сумма или скидка изменились. Проверьте заказ ещё раз")


def apply_promo(db: Session, cart: Cart, code: str) -> None:
    subtotal = sum(line["line_total"] for line in cart_lines(db, cart))
    promo = validate_promo(db, code, subtotal, user_id=cart.user_id)
    cart.promo_code_id = promo.id
    db.flush()


def checkout(
    *,
    user_id: int,
    guest_token: str | None,
    idempotency_key: str,
    recipient_name: str,
    phone: str,
    city: str,
    address: str,
    delivery_method: str,
    payment_method: str,
    comment: str = "",
    checkout_quote: str | None = None,
) -> Order:
    """Serialize SQLite writers so two purchases cannot consume the last SKU.

    Uses a FRESH connection because BEGIN IMMEDIATE must precede reads.
    """
    if delivery_method not in {"pickup", "courier"}:
        raise ShopError("Выберите способ получения")
    if payment_method not in {"cash", "demo_online"}:
        raise ShopError("Выберите способ оплаты")
    if not 10 <= len(idempotency_key) <= 128:
        raise ShopError("Недействительный идентификатор отправки")
    with SessionLocal() as db:
        try:
            db.execute(text("BEGIN IMMEDIATE"))
            existing = db.scalar(select(Order).where(Order.idempotency_key == idempotency_key))
            if existing:
                if existing.user_id != user_id:
                    raise ShopError("Недействительный повторный запрос")
                return existing
            cart = cart_for(db, user_id, guest_token, create=False)
            if cart is None:
                raise ShopError("Корзина пуста")
            totals = summary(db, cart, strict_promo=True)
            if checkout_quote is not None:
                verify_checkout_quote(checkout_quote, user_id, cart, totals)
            if not totals["items"]:
                raise ShopError("Корзина пуста")
            for line in totals["items"]:
                variant = line["variant"]
                if not _available_for_sale(db, variant) or variant.stock < line["quantity"]:
                    raise ShopError(f"Недостаточный остаток для {variant.sku}")
            try:
                delivery_fee = get_delivery_fee(db, delivery_method, totals["total"])
            except ValueError as exc:
                raise ShopError(str(exc)) from exc
            if payment_method == "cash" and not truth(db, "payment.cash_enabled"):
                raise ShopError("Оплата при получении сейчас недоступна")
            if payment_method == "demo_online" and not truth(db, "payment.demo_enabled"):
                raise ShopError("Демонстрационная онлайн-оплата сейчас недоступна")
            order = Order(
                user_id=user_id,
                status="pending",
                customer_email=db.get(User, user_id).email,
                recipient_name=recipient_name.strip(),
                contact_phone=phone.strip(),
                delivery_city=city.strip(),
                delivery_address=address.strip(),
                delivery_method=delivery_method,
                payment_method=payment_method,
                payment_status=(
                    "demo_pending" if payment_method == "demo_online" else "cash_on_delivery"
                ),
                subtotal_tyiyn=totals["subtotal"],
                discount_tyiyn=totals["discount"],
                delivery_fee_tyiyn=delivery_fee,
                total_tyiyn=totals["total"] + delivery_fee,
                promo_code_id=totals["promo"].id if totals["promo"] else None,
                promo_code_snapshot=totals["promo"].code if totals["promo"] else None,
                idempotency_key=idempotency_key,
                customer_comment=comment.strip()[:1000],
            )
            db.add(order)
            db.flush()
            left_discount = totals["discount"]
            for index, line in enumerate(totals["items"]):
                variant = line["variant"]
                line_discount = (
                    left_discount
                    if index == len(totals["items"]) - 1
                    else totals["discount"] * line["line_total"] // totals["subtotal"]
                )
                left_discount -= line_discount
                order.items.append(
                    OrderItem(
                        variant_id=variant.id,
                        product_name=variant.product.name,
                        brand_name=variant.product.brand.name,
                        sku=variant.sku,
                        volume_ml=variant.volume_ml,
                        quantity=line["quantity"],
                        unit_price_tyiyn=variant.price_tyiyn,
                        discount_tyiyn=line_discount,
                        line_total_tyiyn=line["line_total"] - line_discount,
                    )
                )
                change_stock(
                    db,
                    variant,
                    -line["quantity"],
                    movement_type="sale",
                    actor_id=user_id,
                    order_id=order.id,
                    reason="Оформление заказа",
                )
            db.add(
                OrderStatusHistory(
                    order_id=order.id,
                    old_status=None,
                    new_status="pending",
                    changed_by_user_id=user_id,
                )
            )
            if totals["promo"]:
                totals["promo"].used_count += 1
                db.add(
                    PromoCodeUsage(
                        promo_code_id=totals["promo"].id,
                        user_id=user_id,
                        order_id=order.id,
                        discount_tyiyn=totals["discount"],
                    )
                )
            for item in list(cart.items):
                db.delete(item)
            cart.promo_code_id = None
            db.commit()
            db.refresh(order)
            return order
        except Exception:
            db.rollback()
            raise


def transition_order(
    db: Session, order_id: int, target: str, actor_id: int, *, is_admin: bool = False
) -> Order:
    """Inventory restoration is idempotent under the same SQLite writer lock."""
    if target not in STATUS_TRANSITIONS:
        raise ShopError("Неизвестный статус")
    # Independent connection avoids upgrading an already-started SQLite read transaction.
    db.expire_all()
    with SessionLocal() as locked:
        locked.execute(text("BEGIN IMMEDIATE"))
        order = locked.get(Order, order_id)
        if not order or (not is_admin and order.user_id != actor_id):
            raise ShopError("Заказ не найден")
        if target not in STATUS_TRANSITIONS.get(order.status, set()):
            raise ShopError("Недопустимое изменение статуса заказа")
        if not is_admin and target != "cancelled":
            raise ShopError("Изменять этот статус может только администратор")
        if not is_admin and order.status not in {"pending", "confirmed"}:
            raise ShopError("Этот заказ уже нельзя отменить")
        previous = order.status
        if target == "cancelled":
            for item in order.items:
                variant = locked.get(ProductVariant, item.variant_id) if item.variant_id else None
                if variant:
                    change_stock(
                        locked,
                        variant,
                        item.quantity,
                        movement_type="cancellation",
                        actor_id=actor_id,
                        order_id=order.id,
                        reason="Отмена заказа",
                    )
            if order.promo_code_id:
                code = locked.get(PromoCode, order.promo_code_id)
                if code and code.used_count > 0:
                    code.used_count -= 1
                for use in locked.scalars(
                    select(PromoCodeUsage).where(PromoCodeUsage.order_id == order.id)
                ):
                    locked.delete(use)
            order.cancelled_at = datetime.now(UTC).replace(tzinfo=None)
        order.status = target
        locked.add(
            OrderStatusHistory(
                order_id=order.id,
                old_status=previous,
                new_status=target,
                changed_by_user_id=actor_id,
            )
        )
        locked.commit()
        locked.refresh(order)
        return order


def complete_demo_payment(order_id: int, user_id: int) -> Order:
    """Record a simulated payment under the same writer lock as cancellation."""
    with SessionLocal() as db:
        try:
            db.execute(text("BEGIN IMMEDIATE"))
            order = db.get(Order, order_id)
            if not order or order.user_id != user_id:
                raise ShopError("Заказ не найден")
            if order.payment_method != "demo_online" or order.status == "cancelled":
                raise ShopError("Демонстрационная оплата недоступна")
            if order.payment_status != "demo_paid":
                order.payment_status = "demo_paid"
                db.commit()
            db.refresh(order)
            return order
        except Exception:
            db.rollback()
            raise
