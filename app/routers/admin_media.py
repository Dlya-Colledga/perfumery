"""Media library routes."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies import csrf_protect, render, require_admin
from app.models import MediaAsset
from app.routers.admin_query import PageNumber
from app.services.audit import audit
from app.services.media import (
    ASSET_TYPES,
    MAX_BYTES,
    MediaError,
    delete_asset,
    get_url,
    references,
    replace_asset,
    upload,
)
from app.services.permissions import ensure_permission

router = APIRouter(prefix="/admin", tags=["media"], dependencies=[Depends(require_admin)])
Db = Annotated[Session, Depends(get_db)]


def _authorize(request):
    ensure_permission(request.state.user, "media")


def _view(request, db, q="", kind="", view="grid", page=1, error=""):
    from app.routers.admin import NAVIGATION

    query = select(MediaAsset)
    kind = kind if kind in ASSET_TYPES else ""
    view = view if view in {"grid", "table"} else "grid"
    if q.strip():
        needle = f"%{q.strip()[:100].casefold()}%"
        query = query.where(
            or_(
                func.unicode_lower(MediaAsset.original_name).like(needle),
                func.unicode_lower(MediaAsset.alt_text).like(needle),
            )
        )
    if kind in ASSET_TYPES:
        query = query.where(MediaAsset.asset_type == kind)
    count = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    pages = max(1, (count + 23) // 24)
    page = min(max(page, 1), pages)
    assets = db.scalars(
        query.order_by(MediaAsset.id.desc()).offset((page - 1) * 24).limit(24)
    ).all()
    return render(
        request,
        "admin/media/index.html",
        nav=NAVIGATION,
        assets=assets,
        get_url=get_url,
        types=sorted(ASSET_TYPES),
        q=q,
        kind=kind,
        view=view,
        page=page,
        pages=pages,
        count=count,
        error=error,
        refs={a.id: references(db, a.id) for a in assets},
        status_code=400 if error else 200,
    )


@router.get("/media")
def media_list(
    request: Request, db: Db, q: str = "", kind: str = "", view: str = "grid", page: PageNumber = 1
):
    _authorize(request)
    return _view(request, db, q, kind, view, page)


@router.post("/media/upload", dependencies=[Depends(csrf_protect)])
def media_upload(
    request: Request,
    db: Db,
    files: Annotated[list[UploadFile], File()],
    asset_type: Annotated[str, Form()] = "general",
    alt_text: Annotated[str, Form()] = "",
):
    _authorize(request)
    if not 1 <= len(files) <= 10:
        return _view(request, db, error="Допустимо до 10 файлов за раз")
    try:
        for file in files:
            asset = upload(
                db,
                file.file.read(MAX_BYTES + 1),
                file.filename or "image",
                asset_type=asset_type,
                alt_text=alt_text,
                user_id=request.state.user.id,
            )
            audit(
                db,
                actor_id=request.state.user.id,
                action="media.upload",
                entity_type="media",
                entity_id=asset.id,
                summary="Загрузка изображения",
            )
        db.commit()
    except MediaError as exc:
        db.rollback()
        return _view(request, db, error=str(exc))
    return RedirectResponse("/admin/media", status_code=303)


@router.post("/media/{asset_id}/edit", dependencies=[Depends(csrf_protect)])
def media_edit(
    request: Request,
    db: Db,
    asset_id: int,
    alt_text: Annotated[str, Form()] = "",
    asset_type: Annotated[str, Form()] = "general",
):
    _authorize(request)
    asset = db.get(MediaAsset, asset_id)
    if not asset:
        raise HTTPException(404, "Изображение не найдено")
    if asset_type not in ASSET_TYPES or len(alt_text) > 255:
        raise HTTPException(400, "Некорректные метаданные")
    audit(
        db,
        actor_id=request.state.user.id,
        action="media.edit",
        entity_type="media",
        entity_id=asset.id,
        summary="Редактирование метаданных",
    )
    asset.alt_text = alt_text.strip()
    asset.asset_type = asset_type
    db.commit()
    return RedirectResponse("/admin/media", status_code=303)


@router.post("/media/{asset_id}/delete", dependencies=[Depends(csrf_protect)])
def media_delete(request: Request, db: Db, asset_id: int):
    _authorize(request)
    asset = db.get(MediaAsset, asset_id)
    if not asset:
        raise HTTPException(404, "Изображение не найдено")
    try:
        delete_asset(db, asset)
        audit(
            db,
            actor_id=request.state.user.id,
            action="media.delete",
            entity_type="media",
            entity_id=asset_id,
            summary="Удаление изображения",
        )
        db.commit()
    except MediaError as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from exc
    return RedirectResponse("/admin/media", status_code=303)


@router.post("/media/{asset_id}/replace", dependencies=[Depends(csrf_protect)])
def media_replace(
    request: Request,
    db: Db,
    asset_id: int,
    file: Annotated[UploadFile, File()],
):
    _authorize(request)
    asset = db.get(MediaAsset, asset_id)
    if asset is None:
        raise HTTPException(404, "Изображение не найдено")
    try:
        old_checksum = asset.checksum
        replace_asset(
            db,
            asset,
            file.file.read(MAX_BYTES + 1),
            file.filename or "image",
        )
        audit(
            db,
            actor_id=request.state.user.id,
            action="media.replace",
            entity_type="media",
            entity_id=asset_id,
            summary="Заменено изображение медиатеки",
            old_values={"checksum": old_checksum},
            new_values={"checksum": asset.checksum},
        )
        db.commit()
    except MediaError as exc:
        db.rollback()
        return _view(request, db, error=str(exc))
    return RedirectResponse("/admin/media?replaced=1", status_code=303)
