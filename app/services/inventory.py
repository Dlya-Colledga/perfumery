"""Stock changes and audit records share the same SQL transaction."""

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models import ProductVariant, StockMovement
from app.services.audit import audit


class InventoryError(ValueError):
    pass


MANUAL_TYPES = {"receipt", "writeoff", "adjustment", "return"}


def change_stock(
    db: Session,
    variant: ProductVariant,
    delta: int,
    *,
    movement_type: str,
    actor_id: int | None = None,
    order_id: int | None = None,
    reason: str = "",
) -> StockMovement | None:
    """Called only inside a transaction where the SQLite writer has been reserved."""
    if movement_type not in {
        "initial",
        "receipt",
        "writeoff",
        "adjustment",
        "sale",
        "return",
        "cancellation",
    }:
        raise InventoryError("Недопустимая складская операция")
    if not isinstance(delta, int) or abs(delta) > 10_000_000:
        raise InventoryError("Некорректное изменение остатка")
    if not delta:
        return None
    before = variant.stock
    after = before + delta
    if after < 0 or after > 10_000_000:
        raise InventoryError("Недостаточный остаток или превышен лимит склада")
    variant.stock = after
    movement = StockMovement(
        variant_id=variant.id,
        movement_type=movement_type,
        quantity_delta=delta,
        stock_before=before,
        stock_after=after,
        reason=reason[:500],
        order_id=order_id,
        actor_user_id=actor_id,
    )
    db.add(movement)
    return movement


def adjust_inventory(
    variant_id: int,
    *,
    operation: str,
    amount: int,
    reason: str,
    actor_id: int,
) -> int:
    """Reserves an SQLite writer transaction before reading the current balance."""
    if operation not in MANUAL_TYPES:
        raise InventoryError("Выберите тип складской операции")
    if not reason.strip() or len(reason) > 500:
        raise InventoryError("Укажите причину операции (до 500 символов)")
    if not 0 <= amount <= 10_000_000:
        raise InventoryError("Некорректное количество")
    with SessionLocal() as db:
        try:
            db.execute(text("BEGIN IMMEDIATE"))
            variant = db.get(ProductVariant, variant_id)
            if variant is None:
                raise InventoryError("SKU не найден")
            before = variant.stock
            if operation == "adjustment":
                delta = amount - before
            elif operation in {"receipt", "return"}:
                if amount == 0:
                    raise InventoryError("Количество должно быть больше нуля")
                delta = amount
            else:
                if amount == 0:
                    raise InventoryError("Количество должно быть больше нуля")
                delta = -amount
            change_stock(
                db, variant, delta, movement_type=operation, actor_id=actor_id, reason=reason
            )
            audit(
                db,
                actor_id=actor_id,
                action="inventory.adjust",
                entity_type="product_variant",
                entity_id=variant.id,
                summary=f"Изменение склада: {variant.sku}",
                old_values={"stock": before},
                new_values={"stock": variant.stock},
            )
            db.commit()
            return variant.stock
        except Exception:
            db.rollback()
            raise
