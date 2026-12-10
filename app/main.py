"""ÉLIXIR local FastAPI application entrypoint."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.core.settings import get_settings
from app.dependencies import context_cookies, prepare_context, render
from app.models import Cart, CartItem
from app.routers import admin, auth, public, shop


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
    yield


app = FastAPI(title="ÉLIXIR", description="Парфюмерия с характером", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
app.include_router(auth.router)
app.include_router(public.router)
app.include_router(shop.router)
app.include_router(admin.router)


@app.middleware("http")
async def request_security(request: Request, call_next):
    if request.url.path.startswith("/static/"):
        return await call_next(request)
    with SessionLocal() as db:
        prepare_context(request, db)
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


@app.exception_handler(HTTPException)
async def friendly_http_error(request: Request, error: HTTPException):
    if request.url.path.startswith("/static/"):
        return Response(status_code=error.status_code)
    if not hasattr(request.state, "csrf_token"):
        return Response(str(error.detail), status_code=error.status_code)
    return render(
        request,
        "public/error.html",
        status_code=error.status_code,
        code=error.status_code,
        error=str(error.detail),
    )


@app.get("/health", include_in_schema=False)
def health():
    return {"status": "ok", "service": "ÉLIXIR", "timestamp": datetime.now(UTC).isoformat()}
