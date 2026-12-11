"""Product-specific administration: listing, editor, SKU, photos and fragrance notes."""

from math import ceil
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.database import get_db
from app.dependencies import csrf_protect, render, require_admin
from app.models import (
    Brand,
    Category,
    FragranceFamily,
    FragranceNote,
    MediaAsset,
    Product,
    ProductImage,
    ProductNote,
    ProductVariant,
)
from app.routers.admin_query import FilterId, PageNumber
from app.services.audit import audit
from app.services.permissions import require_permission
from app.services.products import (
    ProductError,
    apply_product_form,
    save_variant,
    validate_publication,
)

router = APIRouter(
    prefix="/admin",
    dependencies=[Depends(require_admin), Depends(require_permission("catalog"))],
    tags=["catalog administration"],
)
Db = Annotated[Session, Depends(get_db)]

NAV = [
    ("/admin", "Обзор"),
    ("/admin/products", "Товары"),
    ("/admin/inventory", "Склад"),
    ("/admin/orders", "Заказы"),
    ("/admin/media", "Медиатека"),
    ("/admin/brands", "Бренды"),
    ("/admin/categories", "Категории"),
    ("/admin/families", "Семейства"),
    ("/admin/notes", "Ноты"),
    ("/admin/promos", "Промокоды"),
]


def _product(db: Session, product_id: int) -> Product:
    product = db.scalar(
        select(Product)
        .where(Product.id == product_id)
        .options(
            selectinload(Product.images).selectinload(ProductImage.media_asset),
            selectinload(Product.notes).selectinload(ProductNote.note),
            selectinload(Product.variants),
        )
    )
    if product is None:
        raise HTTPException(404, "Товар не найден")
    return product


def _options(db: Session) -> dict:
    return {
        "brands": db.scalars(select(Brand).order_by(Brand.name)).all(),
        "categories": db.scalars(select(Category).order_by(Category.name)).all(),
        "families": db.scalars(select(FragranceFamily).order_by(FragranceFamily.name)).all(),
        "notes": db.scalars(select(FragranceNote).order_by(FragranceNote.name)).all(),
    }


def _edit_page(
    request: Request, db: Session, product=None, *, error=None, values=None, status_code=200
):
    return render(
        request,
        "admin/products/editor.html",
        nav=NAV,
        status_code=status_code,
        product=product,
        values=values or {},
        errors={error.field: str(error)} if isinstance(error, ProductError) else {},
        error=str(error) if error else "",
        media_assets=db.scalars(
            select(MediaAsset).order_by(MediaAsset.created_at.desc()).limit(36)
        ).all(),
        **_options(db),
    )


@router.get("/products")
def products_list(
    request: Request,
    db: Db,
    q: str = "",
    status: str = "",
    brand_id: FilterId = None,
    category_id: FilterId = None,
    sort: str = "updated",
    page: PageNumber = 1,
):
    stmt = select(Product)
    q = q.strip()[:100]
    status = status if status in {"draft", "published", "archived"} else ""
    if q:
        pattern = f"%{q.casefold()}%"
        stmt = stmt.where(
            func.unicode_lower(Product.name).like(pattern)
            | func.unicode_lower(Product.slug).like(pattern)
        )
    if status in {"draft", "published", "archived"}:
        stmt = stmt.where(Product.status == status)
    if brand_id:
        stmt = stmt.where(Product.brand_id == brand_id)
    if category_id:
        stmt = stmt.where(Product.category_id == category_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    ordering = {
        "updated": Product.updated_at.desc(),
        "new": Product.created_at.desc(),
        "name": Product.name.asc(),
        "status": Product.status.asc(),
    }
    sort = sort if sort in ordering else "updated"
    page = min(max(1, page), max(1, ceil(total / 20)))
    records = db.scalars(
        stmt.order_by(ordering[sort], Product.id.desc()).offset((page - 1) * 20).limit(20)
    ).all()
    return render(
        request,
        "admin/products/list.html",
        nav=NAV,
        products=records,
        total=total,
        page=page,
        pages=max(1, ceil(total / 20)),
        q=q,
        status=status,
        brand_id=brand_id,
        category_id=category_id,
        sort=sort,
        **_options(db),
    )


@router.get("/products/new")
def new_product(request: Request, db: Db):
    return _edit_page(request, db)


@router.get("/products/{product_id}/edit")
def edit_product(request: Request, db: Db, product_id: int):
    return _edit_page(request, db, _product(db, product_id))


async def _save_photos(db: Session, request: Request, product: Product, form) -> None:
    from app.services.media import MediaError, get_url, upload

    files = [item for item in form.getlist("photos") if getattr(item, "filename", None)]
    if len(files) > 12:
        raise ProductError("images", "За один раз можно загрузить до 12 фотографий")
    for uploaded in files:
        data = await uploaded.read(5_000_001)
        if len(data) > 5_000_000:
            raise ProductError("images", "Файл превышает 5 МБ")
        try:
            asset = upload(
                db,
                data,
                uploaded.filename,
                asset_type="products",
                alt_text=str(form.get("alt_text", ""))[:255] or product.name,
                user_id=request.state.user.id,
            )
        except MediaError as exc:
            raise ProductError("images", str(exc)) from exc
        db.flush()
        image = ProductImage(
            product_id=product.id,
            media_asset_id=asset.id,
            path=get_url(asset),
            alt_text=str(form.get("alt_text", ""))[:255] or product.name,
            sort_order=max((photo.sort_order for photo in product.images), default=-1) + 1,
            is_primary=not product.images,
        )
        product.images.append(image)
        db.flush()


async def _save_product_form(request: Request, db: Session, product_id: int | None = None):
    product = _product(db, product_id) if product_id is not None else Product()
    form = await request.form()
    try:
        apply_product_form(db, product, form)
        if product_id is None:
            db.add(product)
            db.flush()
            if str(form.get("sku", "")).strip():
                save_variant(db, product, form, variant=None, actor_id=request.state.user.id)
        await _save_photos(db, request, product, form)
        if product.status == "published":
            db.flush()
            validate_publication(product, db)
        audit(
            db,
            actor_id=request.state.user.id,
            action="products.update" if product_id else "products.create",
            entity_type="product",
            entity_id=product.id,
            summary=f"{'Редактирование' if product_id else 'Создание'} товара: {product.name}",
        )
        db.commit()
    except (ProductError, IntegrityError, ValueError) as exc:
        db.rollback()
        error = (
            exc
            if isinstance(exc, ProductError)
            else ProductError("name", "Не удалось сохранить: проверьте уникальность и значения")
        )
        return _edit_page(
            request,
            db,
            _product(db, product_id) if product_id else None,
            error=error,
            values=form,
        )
    return RedirectResponse(f"/admin/products/{product.id}/edit?saved=1", status_code=303)


@router.post("/products/new", dependencies=[Depends(csrf_protect)])
async def create_product(request: Request, db: Db):
    return await _save_product_form(request, db)


@router.post("/products/{product_id}/edit", dependencies=[Depends(csrf_protect)])
async def update_product(request: Request, db: Db, product_id: int):
    return await _save_product_form(request, db, product_id)


@router.post("/products/bulk", dependencies=[Depends(csrf_protect)])
async def bulk_products(request: Request, db: Db):
    form = await request.form()
    action = str(form.get("action", ""))
    try:
        ids = sorted({int(v) for v in form.getlist("selected")})
    except ValueError as exc:
        raise HTTPException(400, "Недопустимый выбор товара") from exc
    if not ids or len(ids) > 100:
        raise HTTPException(400, "Выберите от одного до ста товаров")
    if action not in {"publish", "archive", "draft", "category"}:
        raise HTTPException(400, "Неизвестная операция")
    products = db.scalars(select(Product).where(Product.id.in_(ids))).all()
    if len(products) != len(ids):
        raise HTTPException(404, "Один или несколько товаров отсутствуют")
    try:
        category_id = int(str(form.get("category_id", "0")))
    except ValueError:
        category_id = 0
    if action == "category" and not db.get(Category, category_id):
        raise HTTPException(400, "Выберите категорию")
    try:
        for product in products:
            before = product.status
            if action == "publish":
                validate_publication(product, db)
                product.status, product.is_active = "published", True
            elif action in {"archive", "draft"}:
                product.status, product.is_active = (
                    ("archived", False) if action == "archive" else ("draft", False)
                )
            else:
                product.category_id = category_id
                if product.status == "published":
                    validate_publication(product, db)
            audit(
                db,
                actor_id=request.state.user.id,
                action=f"products.bulk.{action}",
                entity_type="product",
                entity_id=product.id,
                summary=f"Массовая операция: {action}",
                old_values={"status": before},
                new_values={"status": product.status},
            )
        db.commit()
    except ProductError as exc:
        db.rollback()
        raise HTTPException(409, f"Нельзя опубликовать выбранные товары: {exc}") from exc
    return RedirectResponse("/admin/products", status_code=303)


async def _save_variant_form(
    request: Request, db: Session, product_id: int, variant_id: int | None = None
):
    # Reserve the SQLite writer before reading stock to avoid losing a concurrent
    # checkout, cancellation or inventory adjustment.
    db.execute(text("BEGIN IMMEDIATE"))
    product = _product(db, product_id)
    variant = db.get(ProductVariant, variant_id) if variant_id else None
    if variant_id and (variant is None or variant.product_id != product_id):
        raise HTTPException(404, "Вариант товара не найден")
    form = await request.form()
    try:
        save_variant(db, product, form, variant=variant, actor_id=request.state.user.id)
        if product.status == "published":
            validate_publication(product, db)
        audit(
            db,
            actor_id=request.state.user.id,
            action="variant.update" if variant_id else "variant.create",
            entity_type="product",
            entity_id=product.id,
            summary=f"Изменён SKU товара {product.name}",
        )
        db.commit()
    except (ProductError, IntegrityError, ValueError) as exc:
        db.rollback()
        error = (
            exc
            if isinstance(exc, ProductError)
            else ProductError("variants", "Проверьте артикул, объём и цену")
        )
        return _edit_page(request, db, _product(db, product_id), error=error)
    return RedirectResponse(f"/admin/products/{product_id}/edit#variants", status_code=303)


@router.post("/products/{product_id}/variants", dependencies=[Depends(csrf_protect)])
async def create_variant(request: Request, db: Db, product_id: int):
    return await _save_variant_form(request, db, product_id)


@router.post("/products/{product_id}/variants/{variant_id}", dependencies=[Depends(csrf_protect)])
async def update_variant(request: Request, db: Db, product_id: int, variant_id: int):
    return await _save_variant_form(request, db, product_id, variant_id)


@router.post(
    "/products/{product_id}/variants/{variant_id}/archive", dependencies=[Depends(csrf_protect)]
)
def archive_variant(request: Request, db: Db, product_id: int, variant_id: int):
    db.execute(text("BEGIN IMMEDIATE"))
    product = _product(db, product_id)
    variant = db.get(ProductVariant, variant_id)
    if not variant or variant.product_id != product_id:
        raise HTTPException(404, "Вариант товара не найден")
    variant.is_active = False
    if product.status == "published":
        try:
            validate_publication(product, db)
        except ProductError as exc:
            db.rollback()
            raise HTTPException(409, str(exc)) from exc
    audit(
        db,
        actor_id=request.state.user.id,
        action="variant.archive",
        entity_type="product_variant",
        entity_id=variant.id,
        summary=f"Архивирован SKU {variant.sku}",
    )
    db.commit()
    return RedirectResponse(f"/admin/products/{product_id}/edit#variants", status_code=303)


@router.post("/products/{product_id}/images/upload", dependencies=[Depends(csrf_protect)])
async def upload_images(request: Request, db: Db, product_id: int):
    product = _product(db, product_id)
    form = await request.form()
    is_partial = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    try:
        if not any(getattr(file, "filename", None) for file in form.getlist("photos")):
            raise ProductError("images", "Выберите хотя бы одно изображение")
        await _save_photos(db, request, product, form)
        audit(
            db,
            actor_id=request.state.user.id,
            action="product.image.upload",
            entity_type="product",
            entity_id=product.id,
            summary="Загружены фотографии товара",
        )
        db.commit()
    except (ProductError, IntegrityError) as exc:
        db.rollback()
        error = (
            exc
            if isinstance(exc, ProductError)
            else ProductError("images", "Ошибка добавления фотографий")
        )
        if is_partial:
            return PlainTextResponse(str(error), status_code=400)
        return _edit_page(request, db, _product(db, product_id), error=error, status_code=400)
    if is_partial:
        return render(
            request,
            "admin/products/_images.html",
            product=_product(db, product_id),
        )
    return RedirectResponse(f"/admin/products/{product_id}/edit#images", status_code=303)


@router.post("/products/{product_id}/images/attach", dependencies=[Depends(csrf_protect)])
async def attach_image(request: Request, db: Db, product_id: int):
    product = _product(db, product_id)
    form = await request.form()
    try:
        asset_id = int(form.get("asset_id", 0))
    except ValueError as exc:
        raise HTTPException(400, "Выберите изображение") from exc
    asset = db.get(MediaAsset, asset_id)
    if asset is None:
        raise HTTPException(404, "Изображение отсутствует")
    if any(image.media_asset_id == asset_id for image in product.images):
        return RedirectResponse(f"/admin/products/{product_id}/edit#images", status_code=303)
    from app.services.media import get_url

    product.images.append(
        ProductImage(
            media_asset_id=asset.id,
            path=get_url(asset),
            alt_text=asset.alt_text or product.name,
            sort_order=max((item.sort_order for item in product.images), default=-1) + 1,
            is_primary=not product.images,
        )
    )
    audit(
        db,
        actor_id=request.state.user.id,
        action="product.image.attach",
        entity_type="product",
        entity_id=product.id,
        summary=f"Привязано изображение из медиатеки №{asset.id}",
    )
    db.commit()
    return RedirectResponse(f"/admin/products/{product_id}/edit#images", status_code=303)


@router.post(
    "/products/{product_id}/images/{image_id}/primary", dependencies=[Depends(csrf_protect)]
)
def set_primary(request: Request, db: Db, product_id: int, image_id: int):
    product = _product(db, product_id)
    if not any(item.id == image_id for item in product.images):
        raise HTTPException(404, "Фото товара не найдено")
    for image in product.images:
        image.is_primary = False
    db.flush()
    next(image for image in product.images if image.id == image_id).is_primary = True
    audit(
        db,
        actor_id=request.state.user.id,
        action="product.image.primary",
        entity_type="product",
        entity_id=product_id,
        summary=f"Основная фотография изменена: №{image_id}",
    )
    db.commit()
    return RedirectResponse(f"/admin/products/{product_id}/edit#images", status_code=303)


@router.post("/products/{product_id}/images/{image_id}/move", dependencies=[Depends(csrf_protect)])
async def move_image(request: Request, db: Db, product_id: int, image_id: int):
    product = _product(db, product_id)
    photos = sorted(product.images, key=lambda image: (image.sort_order, image.id))
    index = next((i for i, photo in enumerate(photos) if photo.id == image_id), -1)
    if index < 0:
        raise HTTPException(404, "Фото товара не найдено")
    direction = str((await request.form()).get("direction", ""))
    next_index = index + (1 if direction == "down" else -1 if direction == "up" else 0)
    if 0 <= next_index < len(photos) and next_index != index:
        photos[index], photos[next_index] = photos[next_index], photos[index]
        temporary_offset = min((photo.sort_order for photo in photos), default=0) - len(photos) - 1
        for position, photo in enumerate(photos):
            photo.sort_order = temporary_offset + position
        db.flush()
        for position, photo in enumerate(photos):
            photo.sort_order = position
        db.flush()
        audit(
            db,
            actor_id=request.state.user.id,
            action="product.image.order",
            entity_type="product",
            entity_id=product_id,
            summary=f"Изменён порядок фотографий, изображение №{image_id}",
        )
        db.commit()
    return RedirectResponse(f"/admin/products/{product_id}/edit#images", status_code=303)


@router.post("/products/{product_id}/images/{image_id}/alt", dependencies=[Depends(csrf_protect)])
async def update_alt(request: Request, db: Db, product_id: int, image_id: int):
    image = db.get(ProductImage, image_id)
    if image is None or image.product_id != product_id:
        raise HTTPException(404, "Фото товара не найдено")
    image.alt_text = str((await request.form()).get("alt_text", "")).strip()[:255]
    audit(
        db,
        actor_id=request.state.user.id,
        action="product.image.alt",
        entity_type="product_image",
        entity_id=image.id,
        summary="Изменён альтернативный текст",
    )
    db.commit()
    return RedirectResponse(f"/admin/products/{product_id}/edit#images", status_code=303)


@router.post(
    "/products/{product_id}/images/{image_id}/remove", dependencies=[Depends(csrf_protect)]
)
def remove_image(request: Request, db: Db, product_id: int, image_id: int):
    product = _product(db, product_id)
    image = next((item for item in product.images if item.id == image_id), None)
    if image is None:
        raise HTTPException(404, "Фото товара не найдено")
    if product.status == "published" and len(product.images) == 1:
        raise HTTPException(409, "Нельзя удалить последнюю фотографию опубликованного товара")
    was_primary = image.is_primary
    product.images.remove(image)
    db.delete(image)
    db.flush()
    if was_primary and product.images:
        product.images[0].is_primary = True
    audit(
        db,
        actor_id=request.state.user.id,
        action="product.image.remove",
        entity_type="product",
        entity_id=product_id,
        summary=f"Изображение №{image_id} отсоединено от товара",
    )
    db.commit()
    return RedirectResponse(f"/admin/products/{product_id}/edit#images", status_code=303)


@router.post("/products/{product_id}/notes", dependencies=[Depends(csrf_protect)])
async def add_product_note(request: Request, db: Db, product_id: int):
    product = _product(db, product_id)
    form = await request.form()
    phase = str(form.get("phase", ""))
    if phase not in {"top", "heart", "base"}:
        raise HTTPException(400, "Выберите часть пирамиды")
    try:
        note_id = int(form.get("note_id", 0))
    except ValueError as exc:
        raise HTTPException(400, "Выберите ноту") from exc
    if not note_id:
        new_name = str(form.get("new_note", "")).strip()[:120]
        if len(new_name) < 2:
            raise HTTPException(400, "Выберите или создайте ноту")
        from app.services.products import slugify

        slug = slugify(new_name)
        note = db.scalar(select(FragranceNote).where(FragranceNote.slug == slug))
        if note is None:
            note = FragranceNote(name=new_name, slug=slug)
            db.add(note)
            db.flush()
        note_id = note.id
    elif not db.get(FragranceNote, note_id):
        raise HTTPException(404, "Нота отсутствует")
    if any(item.note_id == note_id and item.phase == phase for item in product.notes):
        return RedirectResponse(f"/admin/products/{product_id}/edit#pyramid", status_code=303)
    order = max((item.sort_order for item in product.notes if item.phase == phase), default=-1) + 1
    db.add(ProductNote(product_id=product_id, note_id=note_id, phase=phase, sort_order=order))
    audit(
        db,
        actor_id=request.state.user.id,
        action="product.note.add",
        entity_type="product",
        entity_id=product_id,
        summary=f"Добавлена нота №{note_id} ({phase})",
    )
    db.commit()
    return RedirectResponse(f"/admin/products/{product_id}/edit#pyramid", status_code=303)


@router.post(
    "/products/{product_id}/notes/{note_id}/{phase}/remove", dependencies=[Depends(csrf_protect)]
)
def remove_product_note(request: Request, db: Db, product_id: int, note_id: int, phase: str):
    assignment = db.get(ProductNote, (product_id, note_id, phase))
    if assignment is None:
        raise HTTPException(404, "Нота отсутствует в пирамиде")
    db.delete(assignment)
    audit(
        db,
        actor_id=request.state.user.id,
        action="product.note.remove",
        entity_type="product",
        entity_id=product_id,
        summary=f"Удалена нота №{note_id} ({phase})",
    )
    db.commit()
    return RedirectResponse(f"/admin/products/{product_id}/edit#pyramid", status_code=303)


@router.post(
    "/products/{product_id}/notes/{note_id}/{phase}/move", dependencies=[Depends(csrf_protect)]
)
async def move_product_note(request: Request, db: Db, product_id: int, note_id: int, phase: str):
    product = _product(db, product_id)
    notes = sorted((n for n in product.notes if n.phase == phase), key=lambda n: n.sort_order)
    index = next((i for i, n in enumerate(notes) if n.note_id == note_id), -1)
    if index < 0:
        raise HTTPException(404, "Нота отсутствует в пирамиде")
    direction = str((await request.form()).get("direction", ""))
    next_index = index + (1 if direction == "down" else -1 if direction == "up" else 0)
    if 0 <= next_index < len(notes) and next_index != index:
        notes[index].sort_order, notes[next_index].sort_order = (
            notes[next_index].sort_order,
            notes[index].sort_order,
        )
        audit(
            db,
            actor_id=request.state.user.id,
            action="product.note.order",
            entity_type="product",
            entity_id=product_id,
            summary=f"Изменён порядок нот ({phase})",
        )
        db.commit()
    return RedirectResponse(f"/admin/products/{product_id}/edit#pyramid", status_code=303)
