"""Opaque server-side sessions, registration and password management."""

import time
from collections import OrderedDict
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import (
    SESSION_COOKIE,
    check_password,
    hash_password,
    random_token,
    session_expiry,
    token_hash,
)
from app.core.settings import get_settings
from app.dependencies import csrf_protect, render, require_user
from app.models import Session as LoginSession
from app.models import User
from app.schemas.forms import RegistrationInput
from app.services.store import merge_guest_cart

router = APIRouter(tags=["authentication"])
Db = Annotated[Session, Depends(get_db)]
Csrf = Annotated[None, Depends(csrf_protect)]

_WINDOW_SECONDS = 15 * 60
_MAX_KEYS = 4096
_ATTEMPTS: OrderedDict[str, list[float]] = OrderedDict()
_IP_ATTEMPTS: OrderedDict[str, list[float]] = OrderedDict()
_REGISTER_ATTEMPTS: OrderedDict[str, list[float]] = OrderedDict()
_DUMMY_PASSWORD_HASH = hash_password(random_token())


def _recent(cache: OrderedDict[str, list[float]], key: str) -> list[float]:
    now = time.monotonic()
    attempts = [record for record in cache.get(key, ()) if now - record < _WINDOW_SECONDS]
    if attempts:
        cache[key] = attempts
        cache.move_to_end(key)
    else:
        cache.pop(key, None)
    while len(cache) > _MAX_KEYS:
        cache.popitem(last=False)
    return attempts


def _login_limited(key: str, ip: str) -> bool:
    return len(_recent(_ATTEMPTS, key)) >= 7 or len(_recent(_IP_ATTEMPTS, ip)) >= 30


def _record_failed_login(key: str, ip: str) -> None:
    _ATTEMPTS.setdefault(key, []).append(time.monotonic())
    _IP_ATTEMPTS.setdefault(ip, []).append(time.monotonic())
    for cache, current_key in ((_ATTEMPTS, key), (_IP_ATTEMPTS, ip)):
        cache.move_to_end(current_key)
        while len(cache) > _MAX_KEYS:
            cache.popitem(last=False)


def _start_session(db: Session, request: Request, user: User) -> RedirectResponse:
    key = random_token()
    db.add(
        LoginSession(
            user_id=user.id,
            token_hash=token_hash(key),
            csrf_token=random_token(),
            expires_at=session_expiry(),
        )
    )
    merge_guest_cart(db, user.id, request.state.guest_token)
    db.commit()
    response = RedirectResponse(url="/profile", status_code=303)
    response.set_cookie(
        SESSION_COOKIE,
        key,
        max_age=get_settings().session_hours * 3600,
        secure=get_settings().secure_cookies or request.url.scheme == "https",
        httponly=True,
        samesite="lax",
    )
    return response


@router.get("/auth/login")
def login_page(request: Request):
    return render(request, "public/login.html")


@router.get("/login")
def login_alias():
    return RedirectResponse("/auth/login", status_code=302)


@router.post("/auth/login", dependencies=[Depends(csrf_protect)])
def login(
    request: Request,
    db: Db,
    email: Annotated[str, Form()],
    password: Annotated[str, Form()],
):
    ip = request.client.host if request.client else "unknown"
    normal_email = email.strip().lower()
    key = f"{ip}:{normal_email[:254]}"
    if _login_limited(key, ip):
        return render(
            request,
            "public/login.html",
            status_code=429,
            error="Слишком много попыток. Повторите позднее.",
        )
    if len(normal_email) > 254:
        _record_failed_login(key, ip)
        return render(
            request, "public/login.html", status_code=400, error="Неверный email или пароль"
        )
    user = db.scalar(select(User).where(User.email == normal_email))
    if user and user.is_active:
        valid_password = check_password(password, user.password_hash)
    else:
        # Equalize Argon2 work for unknown/disabled accounts to avoid email enumeration.
        check_password(password, _DUMMY_PASSWORD_HASH)
        valid_password = False
    if not valid_password:
        _record_failed_login(key, ip)
        return render(
            request, "public/login.html", status_code=400, error="Неверный email или пароль"
        )
    _ATTEMPTS.pop(key, None)
    return _start_session(db, request, user)


@router.get("/auth/register")
def registration_page(request: Request):
    return render(request, "public/register.html")


@router.get("/register")
def registration_alias():
    return RedirectResponse("/auth/register", status_code=302)


@router.post("/auth/register", dependencies=[Depends(csrf_protect)])
def register(
    request: Request,
    db: Db,
    email: Annotated[str, Form()],
    password: Annotated[str, Form()],
    password_confirm: Annotated[str, Form()],
    first_name: Annotated[str, Form()] = "",
    last_name: Annotated[str, Form()] = "",
    full_name: Annotated[str, Form()] = "",
):
    ip = request.client.host if request.client else "unknown"
    if len(_recent(_REGISTER_ATTEMPTS, ip)) >= 10:
        return render(
            request,
            "public/register.html",
            status_code=429,
            error="Слишком много попыток регистрации. Повторите позднее.",
        )
    _REGISTER_ATTEMPTS.setdefault(ip, []).append(time.monotonic())
    _REGISTER_ATTEMPTS.move_to_end(ip)
    while len(_REGISTER_ATTEMPTS) > _MAX_KEYS:
        _REGISTER_ATTEMPTS.popitem(last=False)
    if full_name.strip() and not first_name:
        first_name, _, last_name = full_name.strip().partition(" ")
    try:
        submitted = RegistrationInput.model_validate(
            dict(
                first_name=first_name,
                last_name=last_name,
                email=email,
                password=password,
                password_confirm=password_confirm,
            )
        )
    except ValidationError as exc:
        return render(
            request,
            "public/register.html",
            status_code=400,
            error=". ".join(issue["msg"] for issue in exc.errors(include_input=False)),
        )
    if db.scalar(select(User.id).where(User.email == submitted.email)) is not None:
        return render(
            request, "public/register.html", status_code=400, error="Этот email уже зарегистрирован"
        )
    user = User(
        email=submitted.email,
        first_name=submitted.first_name,
        last_name=submitted.last_name,
        password_hash=hash_password(submitted.password),
        role="customer",
        is_active=True,
    )
    try:
        db.add(user)
        db.flush()
        return _start_session(db, request, user)
    except IntegrityError:
        db.rollback()
        return render(
            request,
            "public/register.html",
            status_code=409,
            error="Не удалось зарегистрировать аккаунт: email уже зарегистрирован.",
        )


@router.post("/auth/logout", dependencies=[Depends(csrf_protect)])
def logout(request: Request, db: Db):
    auth = getattr(request.state, "login_session", None)
    if auth:
        current = db.scalar(select(LoginSession).where(LoginSession.id == auth.id))
        if current:
            db.delete(current)
            db.commit()
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(SESSION_COOKIE)
    return response


@router.post("/profile/password", dependencies=[Depends(csrf_protect)])
def change_password(
    request: Request,
    db: Db,
    current_password: Annotated[str, Form()],
    new_password: Annotated[str, Form()],
    new_password_confirm: Annotated[str, Form()],
):
    user = require_user(request)
    if not check_password(current_password, user.password_hash):
        return render(
            request, "public/profile.html", status_code=400, error="Текущий пароль неверный"
        )
    if not 10 <= len(new_password) <= 256 or new_password != new_password_confirm:
        return render(
            request, "public/profile.html", status_code=400, error="Проверьте новый пароль"
        )
    entity = db.get(User, user.id)
    entity.password_hash = hash_password(new_password)
    now = datetime.now(UTC).replace(tzinfo=None)
    for auth in db.scalars(select(LoginSession).where(LoginSession.user_id == user.id)):
        if auth.id != request.state.login_session.id:
            auth.expires_at = now
    db.commit()
    return RedirectResponse("/profile?updated=password", status_code=303)


@router.post("/profile/edit", dependencies=[Depends(csrf_protect)])
@router.post("/profile", dependencies=[Depends(csrf_protect)])
def edit_profile(
    request: Request,
    db: Db,
    first_name: Annotated[str, Form()] = "",
    last_name: Annotated[str, Form()] = "",
    full_name: Annotated[str, Form()] = "",
    phone: Annotated[str, Form()] = "",
):
    user = require_user(request)
    if full_name.strip() and not first_name:
        first_name, _, last_name = full_name.strip().partition(" ")
    if not 2 <= len(first_name.strip()) <= 80 or len(phone) > 30 or len(last_name) > 80:
        return render(
            request, "public/profile.html", status_code=400, error="Проверьте заполненные поля"
        )
    entity = db.get(User, user.id)
    entity.first_name = first_name.strip()
    entity.last_name = last_name.strip()
    entity.phone = phone.strip()
    db.commit()
    return RedirectResponse("/profile?updated=profile", status_code=303)
