"""ÉLIXIR local FastAPI application entrypoint."""

import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, inspect, or_, select
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.database import SessionLocal
from app.core.settings import get_settings
from app.dependencies import context_cookies, prepare_context, render
from app.models import Cart, CartItem, MediaAsset, Page, SiteSetting
from app.routers import (
    admin,
    admin_content,
    admin_csv,
    admin_dashboard,
    admin_media,
    admin_operations,
    admin_products,
    admin_settings,
    admin_taxonomy,
    auth,
    public,
    shop,
)
from app.services.site_settings import SETTING_FIELDS


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    if settings.environment == "production" and (
        len(settings.session_secret) < 32
        or len(set(settings.session_secret)) < 8
        or not settings.secure_cookies
        or settings.debug
    ):
        raise RuntimeError(
            "Production requires strong SESSION_SECRET (32+ characters), "
            "SECURE_COOKIES=true and DEBUG=false"
        )
    # Never attempt a silent schema upgrade on live customer/order data.
    # Fail clearly instead of emitting an OperationalError on every request.
    with SessionLocal() as db:
        if not inspect(db.connection()).has_table("site_settings"):
            raise RuntimeError(
                "ÉLIXIR SQLite schema is outdated (site_settings is missing). "
                "Back up the DATABASE_URL configured in .env, then run: "
                "uv run alembic upgrade head"
            )
    settings.media_root.mkdir(parents=True, exist_ok=True)
    yield


logger = logging.getLogger(__name__)
PRIVACY_PAGE_SLUGS = (
    "privacy",
    "privacy-policy",
    "privacy-policy-ru",
    "politika-konfidentsialnosti",
)

app = FastAPI(title="ÉLIXIR", description="Парфюмерия с характером", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
app.include_router(auth.router)
app.include_router(public.router)
app.include_router(shop.router)
app.include_router(admin_dashboard.router)
app.include_router(admin_products.router)
app.include_router(admin_taxonomy.router)
app.include_router(admin_media.router)
app.include_router(admin_operations.router)
app.include_router(admin_content.router)
app.include_router(admin_csv.router)
app.include_router(admin_settings.router)
app.include_router(admin.router)


def public_media(storage_key: str):
    """Serve only registered WebP images, never arbitrary files under MEDIA_ROOT."""
    from app.services.media import MediaError, safe_path

    try:
        target = safe_path(storage_key)
    except MediaError as exc:
        raise HTTPException(status_code=404, detail="Медиафайл не найден") from exc
    with SessionLocal() as db:
        known = db.scalar(
            select(MediaAsset.id).where(
                (MediaAsset.storage_key == storage_key) | (MediaAsset.thumbnail_key == storage_key)
            )
        )
    if not known or not target.is_file():
        raise HTTPException(status_code=404, detail="Медиафайл не найден")
    return FileResponse(
        target,
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"},
    )


app.add_api_route(
    f"{get_settings().media_url.rstrip('/')}/{{storage_key:path}}",
    public_media,
    methods=["GET"],
    include_in_schema=False,
)


@app.middleware("http")
async def request_security(request: Request, call_next):
    if (get_settings().media_root.resolve().parent / ".maintenance").exists():
        return Response(
            "Магазин временно находится на обслуживании",
            status_code=503,
            headers={"Retry-After": "120", "Cache-Control": "no-store"},
        )
    if request.url.path.startswith(("/static/", get_settings().media_url.rstrip("/") + "/")):
        return await call_next(request)
    with SessionLocal() as db:
        prepare_context(request, db)
        site_settings = {key: config[1] for key, config in SETTING_FIELDS.items()}
        for setting in db.scalars(select(SiteSetting)):
            if setting.key in site_settings:
                site_settings[setting.key] = setting.value
        request.state.site_settings = site_settings
        request.state.site_pages = [
            {"slug": page.slug, "title": page.title}
            for page in db.scalars(
                select(Page)
                .where(Page.status == "published", Page.is_published.is_(True))
                .order_by(Page.title)
                .limit(20)
            )
        ]
        request.state.site_privacy_slug = db.scalar(
            select(Page.slug)
            .where(
                or_(
                    Page.slug.in_(PRIVACY_PAGE_SLUGS),
                    Page.slug.ilike("%privacy%"),
                    Page.title.ilike("%конфиденциал%"),
                ),
                Page.status == "published",
                Page.is_published.is_(True),
            )
            .order_by(Page.id)
            .limit(1)
        )
        try:
            logo_id = int(site_settings.get("ui.logo_media_id", ""))
        except ValueError:
            logo_id = 0
        logo = db.get(MediaAsset, logo_id) if logo_id else None
        request.state.site_logo_url = logo.url if logo else None
        identity = (
            Cart.user_id == request.state.user.id
            if request.state.user
            else Cart.guest_token == request.state.guest_token
        )
        request.state.cart_count = (
            db.scalar(
                select(func.coalesce(func.sum(CartItem.quantity), 0))
                .join(Cart, Cart.id == CartItem.cart_id)
                .where(identity)
            )
            or 0
        )
    response = await call_next(request)
    context_cookies(request, response)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; script-src 'self'; "
        "style-src 'self'; font-src 'self'; form-action 'self'; "
        "base-uri 'self'; frame-ancestors 'none'; object-src 'none'"
    )
    return response


def _asset_request(request: Request) -> bool:
    path = request.url.path
    return path.startswith(("/static/", get_settings().media_url.rstrip("/") + "/"))


def _error_response(
    request: Request, status_code: int, detail: str, headers: dict | None = None
) -> Response:
    """Keep browser pages branded without breaking API and missing asset responses."""
    if _asset_request(request):
        return Response(status_code=status_code, headers=headers)

    accept = request.headers.get("accept", "")
    if request.url.path.startswith(("/api/", "/openapi.json", "/docs", "/redoc")) or (
        "application/json" in accept and "text/html" not in accept
    ):
        return JSONResponse({"detail": detail}, status_code=status_code, headers=headers)

    if not hasattr(request.state, "csrf_token"):
        return Response(status_code=status_code, headers=headers)

    user = getattr(request.state, "user", None)
    is_admin = (
        request.url.path.startswith("/admin")
        and user is not None
        and user.role == "admin"
        and user.is_active
    )
    template = "admin/error.html" if is_admin else "public/error.html"
    response = render(
        request,
        template,
        status_code=status_code,
        code=status_code,
        error=detail if status_code != 500 else "",
    )
    if headers:
        response.headers.update(headers)
    return response


@app.exception_handler(StarletteHTTPException)
async def friendly_http_error(request: Request, error: StarletteHTTPException):
    return _error_response(request, error.status_code, str(error.detail), error.headers)


@app.exception_handler(Exception)
async def friendly_server_error(request: Request, error: Exception):
    logger.exception("Unexpected request failure: %s", request.url.path, exc_info=error)
    try:
        return _error_response(request, 500, "Внутренняя ошибка сервера")
    except Exception:
        # A database outage must not leak diagnostics or trigger a second rendering failure.
        return Response(status_code=500, content="Внутренняя ошибка сервера")


@app.get("/health", include_in_schema=False)
def health():
    return {"status": "ok", "service": "ÉLIXIR", "timestamp": datetime.now(UTC).isoformat()}


@app.get("/favicon.ico", include_in_schema=False)
def browser_favicon():
    """Browsers requesting the conventional icon path reuse our local SVG."""
    return RedirectResponse("/static/images/favicon.svg", status_code=307)
