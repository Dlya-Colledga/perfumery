"""Administrative CRUD, review moderation, stock and order workflows."""

import re
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.database import get_db
from app.dependencies import csrf_protect, render, require_admin
from app.models import (
    Brand,
    Category,
    FragranceFamily,
    FragranceNote,
    Order,
    OrderItem,
    Product,
    ProductImage,
    ProductNote,
    ProductVariant,
    PromoCode,
    Review,
    User,
)
from app.services.store import STATUS_TRANSITIONS, ShopError, transition_order

router = APIRouter(prefix="/admin", tags=["administration"], dependencies=[Depends(require_admin)])
Db = Annotated[Session, Depends(get_db)]
IMAGE_DIR = Path(__file__).resolve().parents[1] / "static" / "images" / "products"

# Explicit allowlist: client-supplied form names can never alter protected fields.
RESOURCES = {
    "products": (
        Product,
        "Товары",
        [
            "name",
            "slug",
            "brand_id",
            "category_id",
            "family_id",
            "description",
            "concentration",
            "gender",
            "season",
            "occasion",
            "intensity",
            "is_featured",
            "is_active",
        ],
    ),
    "variants": (
        ProductVariant,
        "Варианты товаров",
        [
            "product_id",
            "sku",
            "volume_ml",
            "price_tyiyn",
            "compare_at_price_tyiyn",
            "stock",
            "is_active",
        ],
    ),
    "brands": (Brand, "Бренды", ["name", "slug", "country", "description"]),
    "categories": (Category, "Категории", ["name", "slug", "description"]),
    "families": (FragranceFamily, "Семейства ароматов", ["name", "slug", "description"]),
    "notes": (FragranceNote, "Ноты ароматов", ["name", "slug"]),
    "images": (
        ProductImage,
        "Фотографии",
        ["product_id", "path", "alt_text", "sort_order", "is_primary"],
    ),
    "promos": (
        PromoCode,
        "Промокоды",
        [
            "code",
            "discount_type",
            "discount_value",
            "min_subtotal_tyiyn",
            "max_discount_tyiyn",
            "usage_limit",
            "per_user_limit",
            "is_active",
            "starts_at",
            "expires_at",
        ],
    ),
    "users": (User, "Покупатели", ["first_name", "last_name", "phone", "role", "is_active"]),
    "reviews": (Review, "Отзывы", ["rating", "text", "is_approved"]),
}

NAVIGATION = [
    ("/admin", "Обзор"),
    ("/admin/products", "Товары"),
    ("/admin/variants", "Варианты и склад"),
    ("/admin/brands", "Бренды"),
    ("/admin/categories", "Категории"),
    ("/admin/families", "Семейства"),
    ("/admin/notes", "Ноты"),
    ("/admin/product-notes", "Пирамида ароматов"),
    ("/admin/images", "Фотографии"),
    ("/admin/orders", "Заказы"),
    ("/admin/users", "Пользователи"),
    ("/admin/reviews", "Отзывы"),
    ("/admin/promos", "Промокоды"),
]


def _resource(key: str):
    resource = RESOURCES.get(key)
    if resource is None:
        raise HTTPException(status_code=404, detail="Раздел не найден")
    return resource


def _form_options(db: Session) -> dict:
    """Local FK selects avoid opaque numeric IDs in admin forms."""
    return {
        "brand_id": db.scalars(select(Brand).order_by(Brand.name)).all(),
        "category_id": db.scalars(select(Category).order_by(Category.name)).all(),
        "family_id": db.scalars(select(FragranceFamily).order_by(FragranceFamily.name)).all(),
        "product_id": db.scalars(select(Product).order_by(Product.name)).all(),
        "note_id": db.scalars(select(FragranceNote).order_by(FragranceNote.name)).all(),
    }


@router.get("")
@router.get("/")
def dashboard(request: Request, db: Db):
    values = {
        "products": db.scalar(select(func.count(Product.id)).where(Product.is_active.is_(True)))
        or 0,
        "customers": db.scalar(select(func.count(User.id)).where(User.role == "customer")) or 0,
        "orders": db.scalar(select(func.count(Order.id))) or 0,
        "revenue": db.scalar(
            select(func.coalesce(func.sum(Order.total_tyiyn), 0)).where(Order.status == "delivered")
        )
        or 0,
    }
    recent = db.scalars(select(Order).order_by(Order.created_at.desc()).limit(8)).all()
    low_stock = db.scalars(
        select(ProductVariant)
        .where(ProductVariant.stock <= 5)
        .order_by(ProductVariant.stock)
        .limit(12)
    ).all()
    top_products = db.execute(
        select(OrderItem.product_name, func.sum(OrderItem.quantity).label("qty"))
        .join(Order, Order.id == OrderItem.order_id)
        .where(Order.status == "delivered")
        .group_by(OrderItem.product_name)
        .order_by(func.sum(OrderItem.quantity).desc())
        .limit(5)
    ).all()
    sales_by_day = db.execute(
        select(func.date(Order.created_at), func.sum(Order.total_tyiyn))
        .where(Order.status == "delivered")
        .group_by(func.date(Order.created_at))
        .order_by(func.date(Order.created_at).desc())
        .limit(14)
    ).all()
    return render(
        request,
        "admin/dashboard.html",
        nav=NAVIGATION,
        metrics=values,
        recent_orders=recent,
        low_stock=low_stock,
        top_products=top_products,
        sales_by_day=sales_by_day,
    )


@router.get("/orders")
def orders_list(request: Request, db: Db, status: str = "", q: str = ""):
    query = select(Order)
    if status in STATUS_TRANSITIONS:
        query = query.where(Order.status == status)
    if q.strip().isdigit():
        query = query.where(Order.id == int(q))
    orders = db.scalars(query.order_by(Order.created_at.desc()).limit(200)).all()
    return render(request, "admin/orders.html", nav=NAVIGATION, orders=orders, status=status, q=q)


@router.get("/orders/{order_id}")
def admin_order(request: Request, db: Db, order_id: int):
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Заказ не найден")
    return render(
        request,
        "admin/order.html",
        nav=NAVIGATION,
        order=order,
        transitions=sorted(STATUS_TRANSITIONS[order.status]),
    )


@router.post("/orders/{order_id}/status", dependencies=[Depends(csrf_protect)])
async def update_order_status(request: Request, db: Db, order_id: int):
    form = await request.form()
    target = str(form.get("status", ""))
    try:
        transition_order(db, order_id, target, request.state.user.id, is_admin=True)
    except ShopError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return RedirectResponse(f"/admin/orders/{order_id}", status_code=303)


@router.get("/product-notes")
def product_notes(request: Request, db: Db):
    assignments = db.scalars(
        select(ProductNote)
        .options(selectinload(ProductNote.product), selectinload(ProductNote.note))
        .order_by(ProductNote.product_id, ProductNote.phase)
    ).all()
    return render(
        request,
        "admin/product_notes.html",
        nav=NAVIGATION,
        assignments=assignments,
        options=_form_options(db),
    )


@router.post("/product-notes", dependencies=[Depends(csrf_protect)])
async def product_note_add(request: Request, db: Db):
    form = await request.form()
    phase = str(form.get("phase", ""))
    if phase not in {"top", "heart", "base"}:
        raise HTTPException(status_code=400, detail="Некорректная фаза пирамиды")
    try:
        assignment = ProductNote(
            product_id=int(form["product_id"]),
            note_id=int(form["note_id"]),
            phase=phase,
            sort_order=int(form.get("sort_order", 0)),
        )
        db.add(assignment)
        db.commit()
    except (KeyError, ValueError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(
            status_code=400, detail="Ошибка сохранения ноты (проверьте значения)"
        ) from exc
    return RedirectResponse("/admin/product-notes", status_code=303)


@router.post("/product-notes/delete", dependencies=[Depends(csrf_protect)])
async def product_note_delete(request: Request, db: Db):
    form = await request.form()
    try:
        assignment = db.get(
            ProductNote, (int(form["product_id"]), int(form["note_id"]), str(form["phase"]))
        )
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Неверная нота") from exc
    if assignment:
        db.delete(assignment)
        db.commit()
    return RedirectResponse("/admin/product-notes", status_code=303)


@router.post("/images/upload", dependencies=[Depends(csrf_protect)])
async def upload_product_photo(
    request: Request,
    db: Db,
    file: Annotated[UploadFile, File()],
    product_id: Annotated[int, Form()],
    alt_text: Annotated[str, Form()] = "",
):
    product = db.get(Product, product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Аромат не найден")
    raw = await file.read(5_000_001)
    if len(raw) > 5_000_000 or len(raw) < 32:
        raise HTTPException(status_code=413, detail="Размер изображения должен быть до 5 МБ")
    try:
        with Image.open(BytesIO(raw)) as source:
            if source.format not in {"JPEG", "PNG", "WEBP"}:
                raise ValueError("Тип файла не поддерживается")
            if source.width * source.height > 24_000_000:
                raise ValueError("Слишком большое изображение")
            picture = ImageOps.exif_transpose(source)
            picture.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            picture = picture.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Некорректное изображение") from exc
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"product-{product.id}-{uuid4().hex}.webp"
    destination = (IMAGE_DIR / filename).resolve()
    if not destination.is_relative_to(IMAGE_DIR.resolve()):
        raise HTTPException(status_code=400, detail="Недопустимое имя файла")
    picture.save(destination, format="WEBP", quality=86, method=6)
    order = db.scalar(
        select(func.coalesce(func.max(ProductImage.sort_order), -1)).where(
            ProductImage.product_id == product_id
        )
    )
    for photo in db.scalars(select(ProductImage).where(ProductImage.product_id == product_id)):
        photo.is_primary = False
    db.add(
        ProductImage(
            product_id=product_id,
            path=f"/static/images/products/{filename}",
            alt_text=alt_text.strip()[:255] or product.name,
            sort_order=(order or 0) + 1,
            is_primary=True,
        )
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        (IMAGE_DIR / filename).unlink(missing_ok=True)
        raise HTTPException(status_code=409, detail="Ошибка сохранения фотографии") from exc
    return RedirectResponse("/admin/images", status_code=303)


@router.get("/{resource}")
def list_records(request: Request, db: Db, resource: str, q: str = "", page: int = 1):
    model, title, fields = _resource(resource)
    stmt = select(model)
    if q.strip():
        searchable = [
            getattr(model, field).ilike(f"%{q.strip()[:100]}%")
            for field in ("name", "slug", "code", "email", "sku")
            if hasattr(model, field)
        ]
        if searchable:
            stmt = stmt.where(or_(*searchable))
    count = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    page = max(1, min(page, max(1, (count + 29) // 30)))
    rows = db.scalars(stmt.order_by(model.id.desc()).offset((page - 1) * 30).limit(30)).all()
    return render(
        request,
        "admin/list.html",
        nav=NAVIGATION,
        title=title,
        resource=resource,
        fields=fields,
        records=rows,
        count=count,
        page=page,
        pages=max(1, (count + 29) // 30),
        q=q,
        image_products=(
            db.scalars(select(Product).order_by(Product.name)).all() if resource == "images" else []
        ),
    )


def _edit_view(request: Request, db: Session, resource: str, record=None, error: str = ""):
    model, title, fields = _resource(resource)
    return render(
        request,
        "admin/form.html",
        nav=NAVIGATION,
        title=title,
        resource=resource,
        record=record,
        fields=fields,
        options=_form_options(db),
        error=error,
        create=record is None,
    )


@router.get("/{resource}/new")
def new_record(request: Request, db: Db, resource: str):
    if resource in {"users", "reviews"}:
        raise HTTPException(status_code=403, detail="Пользователей и отзывы создают покупатели")
    return _edit_view(request, db, resource)


@router.get("/{resource}/{record_id}/edit")
def edit_record(request: Request, db: Db, resource: str, record_id: int):
    model, _, _ = _resource(resource)
    record = db.get(model, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Запись не найдена")
    return _edit_view(request, db, resource, record)


def _assign_fields(entity, resource: str, fields: list[str], form, *, creating: bool) -> None:
    for field in fields:
        if field == "role" and resource == "users":
            value = str(form.get(field, entity.role))
            if value not in {"customer", "admin"}:
                raise ValueError("Некорректная роль")
        else:
            value = form.get(field)
        if field in {"is_active", "is_featured", "is_approved", "is_primary"}:
            setattr(entity, field, str(value).lower() in {"on", "1", "true"})
        elif value is None or value == "":
            if field in {
                "family_id",
                "max_discount_tyiyn",
                "usage_limit",
                "starts_at",
                "expires_at",
                "compare_at_price_tyiyn",
            }:
                setattr(entity, field, None)
        elif field in {
            "product_id",
            "brand_id",
            "category_id",
            "family_id",
            "volume_ml",
            "price_tyiyn",
            "stock",
            "intensity",
            "sort_order",
            "discount_value",
            "min_subtotal_tyiyn",
            "max_discount_tyiyn",
            "usage_limit",
            "per_user_limit",
            "rating",
            "compare_at_price_tyiyn",
        }:
            setattr(entity, field, int(str(value)))
        elif field in {"starts_at", "expires_at"}:
            setattr(entity, field, datetime.fromisoformat(str(value)))
        elif field == "path":
            path = str(value)
            if not path.startswith("/static/images/") or ".." in path or "\\" in path:
                raise ValueError("Допустимы только загруженные локальные файлы")
            local = Path(__file__).resolve().parents[1] / path.removeprefix("/")
            if not local.is_file():
                raise ValueError("Изображение отсутствует на сервере")
            setattr(entity, field, path)
        elif field == "slug":
            slug = str(value).strip().lower()
            if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
                raise ValueError("Адрес страницы: только латинские буквы, цифры и дефисы")
            setattr(entity, field, slug)
        else:
            setattr(entity, field, str(value).strip())


@router.post("/{resource}/new", dependencies=[Depends(csrf_protect)])
async def create_record(request: Request, db: Db, resource: str):
    if resource in {"users", "reviews"}:
        raise HTTPException(status_code=403, detail="Создание в этом разделе недоступно")
    model, _, fields = _resource(resource)
    form = await request.form()
    record = model()
    try:
        _assign_fields(record, resource, fields, form, creating=True)
        db.add(record)
        db.commit()
    except (ValueError, TypeError, IntegrityError) as exc:
        db.rollback()
        return _edit_view(
            request, db, resource, record, error=f"Проверьте поля: {type(exc).__name__}"
        )
    return RedirectResponse(f"/admin/{resource}", status_code=303)


@router.post("/{resource}/{record_id}/edit", dependencies=[Depends(csrf_protect)])
async def save_record(request: Request, db: Db, resource: str, record_id: int):
    model, _, fields = _resource(resource)
    record = db.get(model, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Запись не найдена")
    if resource == "users" and record.id == request.state.user.id:
        raise HTTPException(
            status_code=403, detail="Нельзя изменить собственную роль или статус здесь"
        )
    form = await request.form()
    try:
        _assign_fields(record, resource, fields, form, creating=False)
        db.commit()
    except (ValueError, TypeError, IntegrityError) as exc:
        db.rollback()
        return _edit_view(
            request, db, resource, record, error=f"Проверьте поля: {type(exc).__name__}"
        )
    return RedirectResponse(f"/admin/{resource}", status_code=303)


@router.post("/{resource}/{record_id}/delete", dependencies=[Depends(csrf_protect)])
def delete_record(request: Request, db: Db, resource: str, record_id: int):
    model, _, _ = _resource(resource)
    entity = db.get(model, record_id)
    if entity is None:
        raise HTTPException(status_code=404, detail="Запись не найдена")
    if resource in {"users", "reviews"}:
        raise HTTPException(status_code=403, detail="Используйте отключение или модерацию")
    if resource in {"products", "variants"}:
        entity.is_active = False
    else:
        db.delete(entity)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="На запись ссылаются другие данные") from exc
    return RedirectResponse(f"/admin/{resource}", status_code=303)
