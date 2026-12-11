"""Catalog taxonomy editors with media references and archival."""

import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies import csrf_protect, render
from app.models import Brand, Category, MediaAsset
from app.services.audit import audit
from app.services.permissions import require_permission

router = APIRouter(
    prefix="/admin",
    tags=["catalog taxonomy"],
    dependencies=[Depends(require_permission("catalog"))],
)
Db = Annotated[Session, Depends(get_db)]
RESOURCES = {
    "brands": (Brand, "Бренды", "Бренд"),
    "categories": (Category, "Категории", "Категория"),
}
STATUSES = {"draft": "Черновик", "published": "Опубликовано", "archived": "Архив"}


def _kind(request):
    return request.url.path.split("/")[2]


def _record(db, model, record_id):
    record = db.get(model, record_id)
    if record is None:
        raise HTTPException(404, "Запись не найдена")
    return record


def _snapshot(record):
    fields = [
        "name",
        "slug",
        "description",
        "status",
        "sort_order",
        "meta_title",
        "meta_description",
        "media_asset_id",
    ]
    if isinstance(record, Brand):
        fields += ["country", "logo_media_id"]
    return {field: getattr(record, field) for field in fields}


def _editor(request, db, kind, record=None, values=None, error="", status_code=200):
    _, title, singular = RESOURCES[kind]
    if values is None:
        values = _snapshot(record) if record else {"status": "draft", "sort_order": 0}
    return render(
        request,
        "admin/taxonomy/editor.html",
        kind=kind,
        title=title,
        singular=singular,
        record=record,
        values=values,
        error=error,
        status_code=status_code,
        statuses=STATUSES,
        assets=db.scalars(
            select(MediaAsset).order_by(MediaAsset.original_name, MediaAsset.id)
        ).all(),
    )


def _validated(db, model, form, record_id):
    def field(key, limit, *, required=False):
        value = str(form.get(key, "")).strip()
        if (required and not value) or len(value) > limit:
            raise HTTPException(400, f"Проверьте поле «{key}»: до {limit} символов")
        return value

    def asset(key):
        raw = field(key, 18)
        if not raw:
            return None
        if not raw.isascii() or not raw.isdecimal() or int(raw) <= 0:
            raise HTTPException(400, "Некорректное изображение")
        if db.get(MediaAsset, int(raw)) is None:
            raise HTTPException(400, "Изображение отсутствует в медиатеке")
        return int(raw)

    name = field("name", 120, required=True)
    slug = field("slug", 140, required=True).lower()
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise HTTPException(400, "Slug: латиница, цифры и дефисы")
    status = field("status", 16, required=True)
    if status not in STATUSES:
        raise HTTPException(400, "Некорректный статус")
    order = field("sort_order", 9, required=True)
    if not order.isascii() or not order.isdecimal():
        raise HTTPException(400, "Порядок должен быть целым неотрицательным числом")
    duplicate = select(model.id).where(
        or_(func.unicode_lower(model.name) == name.casefold(), model.slug == slug)
    )
    if record_id is not None:
        duplicate = duplicate.where(model.id != record_id)
    if db.scalar(duplicate) is not None:
        raise HTTPException(409, "Название или slug уже используется")
    values = {
        "name": name,
        "slug": slug,
        "description": field("description", 20_000),
        "status": status,
        "sort_order": int(order),
        "meta_title": field("meta_title", 255) or None,
        "meta_description": field("meta_description", 320) or None,
        "media_asset_id": asset("media_asset_id"),
    }
    if model is Brand:
        values.update(country=field("country", 100) or None, logo_media_id=asset("logo_media_id"))
    return values


@router.get("/brands")
@router.get("/categories")
def taxonomy_list(request: Request, db: Db, q: str = "", status: str = ""):
    kind = _kind(request)
    model, title, singular = RESOURCES[kind]
    stmt = select(model)
    q = q.strip()[:140]
    status = status if status in STATUSES else ""
    if q:
        needle = (
            "%" + q.casefold().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        )
        stmt = stmt.where(
            or_(
                func.unicode_lower(model.name).like(needle, escape="\\"),
                model.slug.like(needle, escape="\\"),
            )
        )
    if status in STATUSES:
        stmt = stmt.where(model.status == status)
    return render(
        request,
        "admin/taxonomy/list.html",
        kind=kind,
        title=title,
        singular=singular,
        records=db.scalars(stmt.order_by(model.sort_order, model.name, model.id)).all(),
        statuses=STATUSES,
        q=q,
        status=status,
    )


@router.get("/brands/new")
@router.get("/categories/new")
def taxonomy_new(request: Request, db: Db):
    return _editor(request, db, _kind(request))


@router.get("/brands/{record_id}/edit")
@router.get("/categories/{record_id}/edit")
def taxonomy_edit(request: Request, db: Db, record_id: int):
    kind = _kind(request)
    return _editor(request, db, kind, _record(db, RESOURCES[kind][0], record_id))


@router.post("/brands/new", dependencies=[Depends(csrf_protect)])
@router.post("/categories/new", dependencies=[Depends(csrf_protect)])
async def taxonomy_create(request: Request, db: Db):
    return await _save(request, db, None)


@router.post("/brands/{record_id}/edit", dependencies=[Depends(csrf_protect)])
@router.post("/categories/{record_id}/edit", dependencies=[Depends(csrf_protect)])
async def taxonomy_update(request: Request, db: Db, record_id: int):
    return await _save(request, db, record_id)


async def _save(request: Request, db: Session, record_id: int | None):
    kind = _kind(request)
    model = RESOURCES[kind][0]
    form = await request.form()
    fields = {
        key: str(form.get(key, ""))
        for key in (
            "name",
            "slug",
            "description",
            "status",
            "sort_order",
            "meta_title",
            "meta_description",
            "media_asset_id",
            "country",
            "logo_media_id",
        )
    }
    try:
        # Serialize case-insensitive uniqueness checks against other writers.
        if db.get_bind().dialect.name == "sqlite":
            db.execute(text("BEGIN IMMEDIATE"))
        record = _record(db, model, record_id) if record_id is not None else None
        values = _validated(db, model, form, record_id)
        old_values = _snapshot(record) if record is not None else None
        if record is None:
            record = model()
            db.add(record)
        for key, value in values.items():
            setattr(record, key, value)
        db.flush()
        audit(
            db,
            actor_id=request.state.user.id,
            action=f"{kind}.{'create' if record_id is None else 'update'}",
            entity_type=kind,
            entity_id=record.id,
            summary=f"Сохранение: {record.name}",
            old_values=old_values,
            new_values=values,
        )
        db.commit()
    except (HTTPException, IntegrityError) as exc:
        db.rollback()
        return _editor(
            request,
            db,
            kind,
            _record(db, model, record_id) if record_id is not None else None,
            values=fields,
            error=str(exc.detail)
            if isinstance(exc, HTTPException)
            else "Название, slug или изображение недоступно",
            status_code=exc.status_code if isinstance(exc, HTTPException) else 409,
        )
    return RedirectResponse(f"/admin/{kind}/{record.id}/edit?saved=1", 303)


@router.post("/brands/{record_id}/archive", dependencies=[Depends(csrf_protect)])
@router.post("/categories/{record_id}/archive", dependencies=[Depends(csrf_protect)])
@router.post("/brands/{record_id}/delete", dependencies=[Depends(csrf_protect)])
@router.post("/categories/{record_id}/delete", dependencies=[Depends(csrf_protect)])
def taxonomy_archive(request: Request, db: Db, record_id: int):
    kind = _kind(request)
    if db.get_bind().dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))
    record = _record(db, RESOURCES[kind][0], record_id)
    if record.status != "archived":
        old_status = record.status
        record.status = "archived"
        audit(
            db,
            actor_id=request.state.user.id,
            action=f"{kind}.archive",
            entity_type=kind,
            entity_id=record.id,
            summary=f"Архивирование: {record.name}",
            old_values={"status": old_status},
            new_values={"status": "archived"},
        )
        db.commit()
    return RedirectResponse(f"/admin/{kind}", 303)
