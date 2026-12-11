"""Store configuration, administrator roles, immutable audit and backups."""

from math import ceil
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import hash_password
from app.dependencies import csrf_protect, render, require_admin
from app.models import AuditLog, MediaAsset, User
from app.models import Session as LoginSession
from app.routers.admin_query import PageNumber
from app.services.audit import audit
from app.services.backups import (
    BackupError,
    backup_path,
    create_backup,
    delete_backup,
    list_backups,
    verify_backup,
)
from app.services.permissions import ensure_permission
from app.services.site_settings import SETTING_FIELDS, set_value, value

router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)], tags=["store settings"])
Db = Annotated[Session, Depends(get_db)]

NAV = [
    ("/admin", "Обзор"),
    ("/admin/products", "Товары"),
    ("/admin/orders", "Заказы"),
    ("/admin/media", "Медиатека"),
    ("/admin/settings", "Настройки"),
    ("/admin/staff", "Администраторы"),
    ("/admin/audit", "Журнал"),
    ("/admin/backups", "Резервные копии"),
]
SECTIONS = {"store": "Основное", "delivery": "Доставка", "payment": "Оплата", "ui": "Интерфейс"}
ADMIN_ROLES = {
    "owner": "Владелец",
    "admin": "Администратор",
    "catalog_manager": "Менеджер каталога",
    "order_manager": "Менеджер заказов",
}


def _setting_records(db: Session, section: str) -> list[dict]:
    rows = []
    for key, (kind, _default, _category, title) in SETTING_FIELDS.items():
        if key.split(".", 1)[0] != section:
            continue
        present = value(db, key)
        if kind == "som":
            present = f"{int(present) / 100:.2f}"
        rows.append({"key": key, "kind": kind, "title": title, "value": present})
    return rows


def _settings_page(request: Request, db: Session, *, section="store", error="", status_code=200):
    if section not in SECTIONS:
        raise HTTPException(404, "Раздел настроек отсутствует")
    return render(
        request,
        "admin/settings/index.html",
        nav=NAV,
        section=section,
        sections=SECTIONS,
        rows=_setting_records(db, section),
        assets=db.scalars(select(MediaAsset).order_by(MediaAsset.id.desc()).limit(100)).all(),
        error=error,
        status_code=status_code,
    )


@router.get("/settings")
def settings_page(request: Request, db: Db, section: str = "store"):
    ensure_permission(request.state.user, "settings")
    return _settings_page(request, db, section=section)


@router.post("/settings/{section}", dependencies=[Depends(csrf_protect)])
async def save_settings(request: Request, db: Db, section: str):
    ensure_permission(request.state.user, "settings")
    if section not in SECTIONS:
        raise HTTPException(404, "Раздел отсутствует")
    form = await request.form()
    changed = {}
    try:
        for key, (kind, _default, _category, _label) in SETTING_FIELDS.items():
            if not key.startswith(f"{section}."):
                continue
            raw = (
                ("false" if form.get(key) is None else "true")
                if kind == "bool"
                else form.get(key, "")
            )
            if kind == "media" and raw:
                if db.get(MediaAsset, int(str(raw))) is None:
                    raise ValueError("Указанное изображение отсутствует в медиатеке")
            old = value(db, key)
            new = set_value(db, key, str(raw))
            if old != new:
                changed[key] = {"old": old, "new": new}
        if (
            not value(db, "delivery.courier_enabled") == "true"
            and not value(db, "delivery.pickup_enabled") == "true"
        ):
            raise ValueError("Должен быть доступен хотя бы один способ получения")
        if (
            value(db, "payment.cash_enabled") != "true"
            and value(db, "payment.demo_enabled") != "true"
        ):
            raise ValueError("Должен быть доступен хотя бы один способ оплаты")
        if changed:
            audit(
                db,
                actor_id=request.state.user.id,
                action="settings.update",
                entity_type="site_settings",
                entity_id=section,
                summary=f"Изменены настройки: {SECTIONS[section]}",
                old_values={key: record["old"] for key, record in changed.items()},
                new_values={key: record["new"] for key, record in changed.items()},
            )
        db.commit()
    except (ValueError, TypeError, IntegrityError) as exc:
        db.rollback()
        return _settings_page(request, db, section=section, error=str(exc), status_code=400)
    return RedirectResponse(f"/admin/settings?section={section}&saved=1", status_code=303)


@router.get("/staff")
def staff_list(request: Request, db: Db, error: str = ""):
    ensure_permission(request.state.user, "staff")
    staff = db.scalars(
        select(User).where(User.role == "admin").order_by(User.created_at.desc())
    ).all()
    return render(
        request,
        "admin/settings/staff.html",
        nav=NAV,
        staff=staff,
        roles=ADMIN_ROLES,
        error=error,
    )


@router.post("/staff", dependencies=[Depends(csrf_protect)])
async def staff_create(request: Request, db: Db):
    ensure_permission(request.state.user, "staff")
    form = await request.form()
    email = str(form.get("email", "")).strip().lower()
    first_name = str(form.get("first_name", "")).strip()[:100]
    last_name = str(form.get("last_name", "")).strip()[:100]
    role = str(form.get("admin_role", ""))
    password = str(form.get("password", ""))
    if (
        len(email) > 254
        or not email
        or "@" not in email
        or not first_name
        or role not in ADMIN_ROLES
        or len(password) < 12
        or len(password) > 128
    ):
        return staff_list(request, db, error="Укажите имя, email, роль и пароль от 12 символов")
    if db.scalar(select(User.id).where(User.email == email)):
        return staff_list(request, db, error="Этот email уже зарегистрирован")
    staff = User(
        email=email,
        first_name=first_name,
        last_name=last_name,
        role="admin",
        admin_role=role,
        password_hash=hash_password(password),
        is_active=True,
    )
    try:
        db.add(staff)
        db.flush()
        audit(
            db,
            actor_id=request.state.user.id,
            action="staff.create",
            entity_type="user",
            entity_id=staff.id,
            summary="Создан сотрудник магазина",
            new_values={"admin_role": role},
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        return staff_list(request, db, error="Указанный email уже занят")
    return RedirectResponse("/admin/staff", status_code=303)


def _active_owner_count(db: Session) -> int:
    return (
        db.scalar(
            select(func.count(User.id)).where(
                User.role == "admin",
                User.admin_role == "owner",
                User.is_active.is_(True),
            )
        )
        or 0
    )


@router.post("/staff/{user_id}/update", dependencies=[Depends(csrf_protect)])
async def staff_update(request: Request, db: Db, user_id: int):
    ensure_permission(request.state.user, "staff")
    staff = db.get(User, user_id)
    if not staff or staff.role != "admin":
        raise HTTPException(404, "Сотрудник отсутствует")
    form = await request.form()
    new_role = str(form.get("admin_role", ""))
    active = str(form.get("is_active", "")).lower() in {"true", "on", "1"}
    if new_role not in ADMIN_ROLES:
        raise HTTPException(400, "Неверная роль")
    old_role, old_active = staff.admin_role or "admin", staff.is_active
    if (
        staff.admin_role == "owner"
        and (new_role != "owner" or not active)
        and _active_owner_count(db) <= 1
    ):
        raise HTTPException(409, "Последнего владельца нельзя понизить или заблокировать")
    if staff.id == request.state.user.id and (new_role != old_role or not active):
        raise HTTPException(409, "Свою роль или доступ меняет другой владелец")
    staff.admin_role = new_role
    staff.is_active = active
    if not active or old_role != new_role:
        for login in db.scalars(select(LoginSession).where(LoginSession.user_id == staff.id)):
            db.delete(login)
    audit(
        db,
        actor_id=request.state.user.id,
        action="staff.update",
        entity_type="user",
        entity_id=staff.id,
        summary="Изменены права сотрудника магазина",
        old_values={"admin_role": old_role, "active": old_active},
        new_values={"admin_role": new_role, "active": active},
    )
    db.commit()
    return RedirectResponse("/admin/staff", status_code=303)


@router.get("/audit")
def audit_list(request: Request, db: Db, action: str = "", page: PageNumber = 1):
    ensure_permission(request.state.user, "audit")
    stmt = select(AuditLog)
    if action.strip():
        stmt = stmt.where(AuditLog.action == action.strip()[:80])
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    pages = max(1, ceil(total / 40))
    page = min(max(page, 1), pages)
    logs = db.scalars(
        stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .offset((page - 1) * 40)
        .limit(40)
    ).all()
    return render(
        request,
        "admin/settings/audit.html",
        nav=NAV,
        logs=logs,
        action=action,
        total=total,
        page=page,
        pages=pages,
    )


@router.get("/backups")
def backups_page(request: Request, db: Db):
    ensure_permission(request.state.user, "backups")
    return render(request, "admin/settings/backups.html", nav=NAV, backups=list_backups())


@router.post("/backups/create", dependencies=[Depends(csrf_protect)])
def backups_create(request: Request, db: Db):
    ensure_permission(request.state.user, "backups")
    try:
        backup = create_backup()
    except BackupError as exc:
        raise HTTPException(409, str(exc)) from exc
    audit(
        db,
        actor_id=request.state.user.id,
        action="backups.create",
        entity_type="backup",
        entity_id=backup["name"],
        summary="Создана резервная копия",
    )
    db.commit()
    return RedirectResponse("/admin/backups?created=1", status_code=303)


@router.get("/backups/{name}/download")
def backups_download(request: Request, db: Db, name: str):
    ensure_permission(request.state.user, "backups")
    try:
        path = backup_path(name)
        verify_backup(path)
    except BackupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(path, filename=path.name, media_type="application/zip")


@router.post("/backups/{name}/delete", dependencies=[Depends(csrf_protect)])
def backups_delete(request: Request, db: Db, name: str):
    ensure_permission(request.state.user, "backups")
    try:
        delete_backup(name)
    except BackupError as exc:
        raise HTTPException(404, str(exc)) from exc
    audit(
        db,
        actor_id=request.state.user.id,
        action="backups.delete",
        entity_type="backup",
        entity_id=name,
        summary="Удалена резервная копия",
    )
    db.commit()
    return RedirectResponse("/admin/backups?deleted=1", status_code=303)
