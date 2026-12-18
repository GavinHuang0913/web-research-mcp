from __future__ import annotations

import hmac
import os
from typing import Annotated

from fastapi import (
    APIRouter,
    File,
    Form,
    Header,
    HTTPException,
    UploadFile,
)

from app.xlsx_store import (
    XlsxStoreError,
    save_xlsx_file,
)


router = APIRouter(
    # prefix="/internal/xlsx",
    tags=["internal-xlsx"],
)


def verify_bridge_token(
    authorization: str | None,
) -> None:
    expected = os.getenv(
        "XLSX_BRIDGE_TOKEN",
        "",
    )

    if not expected:
        raise HTTPException(
            status_code=503,
            detail=(
                "XLSX_BRIDGE_TOKEN "
                "is not configured"
            ),
        )

    supplied = ""

    if (
        authorization
        and authorization.lower().startswith(
            "bearer "
        )
    ):
        supplied = (
            authorization[7:]
            .strip()
        )

    if not hmac.compare_digest(
        supplied,
        expected,
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid bridge token",
        )


@router.post("/upload")
async def upload_xlsx(
    file: Annotated[
        UploadFile,
        File(...),
    ],
    source_file_id: Annotated[
        str | None,
        Form(),
    ] = None,
    source_user_id: Annotated[
        str | None,
        Form(),
    ] = None,
    source_chat_id: Annotated[
        str | None,
        Form(),
    ] = None,
    authorization: Annotated[
        str | None,
        Header(),
    ] = None,
) -> dict:
    verify_bridge_token(
        authorization
    )

    content = await file.read()

    try:
        metadata = save_xlsx_file(
            content=content,
            filename=(
                file.filename
                or "workbook.xlsx"
            ),
            content_type=file.content_type,
            source_file_id=source_file_id,
            source_user_id=source_user_id,
            source_chat_id=source_chat_id,
        )

    except XlsxStoreError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    return {
        "status": "ok",
        **metadata,
    }
