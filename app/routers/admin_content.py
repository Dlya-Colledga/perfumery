"""Administrative content management."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies import csrf_protect, render
from app.models import Banner, Collection, CollectionProduct, MediaAsset, Page, Product
from app.services.audit import audit
from app.services.content import (
    PLACEMENTS,
    SECTIONS,
    STATUSES,
    ContentError,
    home_settings,
    number,
    save_banner,
    save_collection,
    save_home,
    save_page,
)
from app.services.permissions import require_permission

router = APIRouter(
    prefix="/admin", tags=["CMS"], dependencies=[Depends(require_permission("content"))]
)
Db = Annotated[Session, Depends(get_db)]
RESOURCES = {
    "banners": (Banner, "Баннеры", save_banner),
    "collections": (Collection, "Коллекции", save_collection),
    "pages": (Page, "Страницы", save_page),
}


def _render(request, template, **context):
    from app.routers.admin import NAVIGATION

    return render(request, f"admin/content/{template}.html", nav=NAVIGATION, **context)


def _resource(kind):
    if kind not in RESOURCES:
        raise HTTPException(404, "Раздел не найден")
    return RESOURCES[kind]


def _record(db, model, record_id):
    record = db.get(model, record_id)
    if record is None:
        raise HTTPException(404, "Запись не найдена")
    return record


def _log(db, request, action, kind, record_id):
    audit(
        db,
        actor_id=request.state.user.id,
        action=action,
        entity_type=kind,
        entity_id=record_id,
        summary=f"CMS: {action} {kind}",
    )


@router.get("/content")
@router.get("/content/home")
def home_editor(request: Request, db: Db):
    return _render(
        request,
        "home",
        settings=home_settings(db),
        sections=SECTIONS,
        collections=db.scalars(select(Collection).order_by(Collection.name)).all(),
    )


@router.post("/content/home", dependencies=[Depends(csrf_protect)])
async def home_save(request: Request, db: Db):
    form = await request.form()
    try:
        save_home(db, form)
        _log(db, request, "update", "home", None)
        db.commit()
    except (ContentError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(
            400, str(exc) if isinstance(exc, ContentError) else "Ошибка сохранения"
        ) from exc
    return RedirectResponse("/admin/content/home", 303)


def _list(request, db, kind):
    model, title, _ = _resource(kind)
    records = db.scalars(select(model).order_by(model.id.desc())).all()
    return _render(request, "list", kind=kind, title=title, records=records)


def _editor(request, db, kind, record=None):
    _, title, _ = _resource(kind)
    return _render(
        request,
        "editor",
        kind=kind,
        title=title,
        record=record,
        assets=db.scalars(select(MediaAsset).order_by(MediaAsset.id.desc())).all(),
        products=db.scalars(select(Product).order_by(Product.name)).all()
        if kind == "collections"
        else [],
        placements=PLACEMENTS,
        statuses=STATUSES,
    )


@router.get("/banners")
@router.get("/collections")
@router.get("/pages")
def content_list(request: Request, db: Db):
    return _list(request, db, request.url.path.rsplit("/", 1)[-1])


@router.get("/content/{kind}/new")
def content_new(request: Request, db: Db, kind: str):
    return _editor(request, db, kind)


@router.get("/content/{kind}/{record_id}/edit")
def content_edit(request: Request, db: Db, kind: str, record_id: int):
    model, _, _ = _resource(kind)
    return _editor(request, db, kind, _record(db, model, record_id))


@router.post("/content/{kind}/new", dependencies=[Depends(csrf_protect)])
@router.post("/content/{kind}/{record_id}/edit", dependencies=[Depends(csrf_protect)])
async def content_save(request: Request, db: Db, kind: str, record_id: int | None = None):
    model, _, save = _resource(kind)
    record = _record(db, model, record_id) if record_id is not None else model()
    form = await request.form()
    try:
        save(db, record, form)
        db.flush()
        _log(db, request, "update" if record_id is not None else "create", kind, record.id)
        db.commit()
    except (ContentError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(
            400,
            str(exc)
            if isinstance(exc, ContentError)
            else "Адрес уже используется или данные неверны",
        ) from exc
    return RedirectResponse(f"/admin/content/{kind}/{record.id}/edit", 303)


@router.post("/content/{kind}/{record_id}/delete", dependencies=[Depends(csrf_protect)])
def content_delete(request: Request, db: Db, kind: str, record_id: int):
    model, _, _ = _resource(kind)
    record = _record(db, model, record_id)
    db.delete(record)
    _log(db, request, "delete", kind, record_id)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Запись используется") from exc
    return RedirectResponse(f"/admin/{kind}", 303)


@router.post("/content/collections/{record_id}/products", dependencies=[Depends(csrf_protect)])
async def collection_assign(request: Request, db: Db, record_id: int):
    _record(db, Collection, record_id)
    form = await request.form()
    try:
        product_id = number(form.get("product_id"), "товар")
        _record(db, Product, product_id)
        item = db.get(CollectionProduct, (record_id, product_id))
        if form.get("action") == "remove":
            if item:
                db.delete(item)
        elif form.get("action") == "save":
            if item is None:
                item = CollectionProduct(collection_id=record_id, product_id=product_id)
            item.sort_order = number(form.get("sort_order", 0))
            db.add(item)
        else:
            raise ContentError("Неизвестное действие")
        _log(db, request, "products", "collections", record_id)
        db.commit()
    except (ContentError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(400, "Некорректные данные товара") from exc
    return RedirectResponse(f"/admin/content/collections/{record_id}/edit", 303)
