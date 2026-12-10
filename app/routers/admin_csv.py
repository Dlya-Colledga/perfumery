"""Catalog import preview and confirmation."""

import base64
import binascii
import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import secret_key
from app.dependencies import csrf_protect, render
from app.routers.admin import NAVIGATION
from app.services.catalog_csv import (
    MAX_BYTES,
    MAX_ROWS,
    CsvError,
    apply_import,
    export_catalog,
    preview_import,
)
from app.services.permissions import require_permission

router = APIRouter(
    prefix="/admin", tags=["catalog-import"], dependencies=[Depends(require_permission("imports"))]
)
Db = Annotated[Session, Depends(get_db)]


def _page(request, *, status_code=200, **context):
    return render(
        request,
        "admin/csv/index.html",
        status_code=status_code,
        nav=NAVIGATION,
        max_rows=MAX_ROWS,
        **context,
    )


def _sign(request, fingerprint):
    message = f"catalog-csv:{request.state.csrf_token}:{fingerprint}".encode()
    return hmac.digest(secret_key(), message, "sha256").hex()


@router.get("/catalog-csv")
def index(request: Request):
    return _page(request)


@router.get("/catalog-csv/export")
def export(db: Db):
    return Response(
        export_catalog(db),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="catalog.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/catalog-csv/preview", dependencies=[Depends(csrf_protect)])
def preview(
    request: Request, db: Db, file: Annotated[UploadFile, File()], mode: Annotated[str, Form()]
):
    try:
        raw = file.file.read(MAX_BYTES + 1)
        result = preview_import(db, raw, mode)
    except CsvError as exc:
        return _page(request, status_code=400, error=str(exc), mode=mode)
    finally:
        file.file.close()
    encoded = base64.b64encode(raw).decode()
    chunks = [encoded[i : i + 500_000] for i in range(0, len(encoded), 500_000)]
    return _page(
        request,
        preview=result,
        mode=mode,
        chunks=chunks if result.valid else [],
        signature=_sign(request, result.fingerprint),
    )


@router.post("/catalog-csv/apply", dependencies=[Depends(csrf_protect)])
def apply(
    request: Request,
    db: Db,
    mode: Annotated[str, Form()],
    payload: Annotated[list[str], Form()],
    fingerprint: Annotated[str, Form()],
    signature: Annotated[str, Form()],
):
    try:
        if (
            len(fingerprint) != 64
            or len(signature) != 64
            or not fingerprint.isascii()
            or not signature.isascii()
            or not hmac.compare_digest(_sign(request, fingerprint), signature)
        ):
            raise CsvError("Недействительное подтверждение. Повторите предпросмотр.")
        if sum(map(len, payload)) > (MAX_BYTES + 2) // 3 * 4:
            raise CsvError("Файл превышает 2 МиБ")
        try:
            raw = base64.b64decode("".join(payload), validate=True)
        except (ValueError, binascii.Error) as exc:
            raise CsvError("Некорректное содержимое файла") from exc
        count = apply_import(db, raw, mode, actor_id=request.state.user.id, expected=fingerprint)
    except CsvError as exc:
        return _page(request, status_code=409, error=str(exc), mode=mode)
    except SQLAlchemyError:
        return _page(
            request,
            status_code=409,
            error="Импорт отменён: конфликт данных. Повторите предпросмотр.",
            mode=mode,
        )
    return _page(request, success=f"Импорт завершён: {count} строк.")
