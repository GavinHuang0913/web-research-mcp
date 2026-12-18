from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries


XLSX_UPLOAD_DIR = Path(
    os.getenv(
        "XLSX_UPLOAD_DIR",
        "/opt/web-research-mcp/data/uploads/xlsx",
    )
)

XLSX_MAX_UPLOAD_MB = int(
    os.getenv("XLSX_MAX_UPLOAD_MB", "25")
)

ALLOWED_EXTENSIONS = {
    ".xlsx",
    ".xlsm",
}

ALLOWED_MIME_TYPES = {
    (
        "application/vnd.openxmlformats-"
        "officedocument.spreadsheetml.sheet"
    ),
    (
        "application/vnd.ms-excel."
        "sheet.macroenabled.12"
    ),
    "application/octet-stream",
}


class XlsxStoreError(RuntimeError):
    pass


def utc_now_iso() -> str:
    return datetime.now(
        timezone.utc
    ).isoformat()


def sanitize_filename(
    filename: str,
) -> str:
    value = Path(filename).name

    value = re.sub(
        r"[^A-Za-z0-9._()\- \u4e00-\u9fff]",
        "_",
        value,
    )

    return value[:180] or "workbook.xlsx"


def workbook_path(
    workbook_id: str,
) -> Path:
    return (
        XLSX_UPLOAD_DIR
        / workbook_id
        / "workbook.xlsx"
    )


def metadata_path(
    workbook_id: str,
) -> Path:
    return (
        XLSX_UPLOAD_DIR
        / workbook_id
        / "metadata.json"
    )


def validate_workbook_id(
    workbook_id: str,
) -> str:
    try:
        return str(uuid.UUID(workbook_id))
    except ValueError as exc:
        raise XlsxStoreError(
            "Invalid workbook_id"
        ) from exc


def save_xlsx_file(
    *,
    content: bytes,
    filename: str,
    content_type: str | None,
    source_file_id: str | None = None,
    source_user_id: str | None = None,
    source_chat_id: str | None = None,
) -> dict[str, Any]:
    if not content:
        raise XlsxStoreError(
            "Uploaded workbook is empty"
        )

    max_bytes = (
        XLSX_MAX_UPLOAD_MB
        * 1024
        * 1024
    )

    if len(content) > max_bytes:
        raise XlsxStoreError(
            "Workbook exceeds maximum size "
            f"of {XLSX_MAX_UPLOAD_MB} MB"
        )

    safe_filename = sanitize_filename(
        filename
    )

    extension = Path(
        safe_filename
    ).suffix.lower()

    if extension not in ALLOWED_EXTENSIONS:
        raise XlsxStoreError(
            "Only .xlsx and .xlsm files "
            "are supported"
        )

    if (
        content_type
        and content_type
        not in ALLOWED_MIME_TYPES
    ):
        raise XlsxStoreError(
            f"Unsupported content type: "
            f"{content_type}"
        )

    #
    # XLSX 是 ZIP container。
    #
    if not content.startswith(b"PK"):
        raise XlsxStoreError(
            "File does not appear to be "
            "a valid XLSX container"
        )

    workbook_id = str(uuid.uuid4())

    target_dir = (
        XLSX_UPLOAD_DIR
        / workbook_id
    )

    target_dir.mkdir(
        parents=True,
        exist_ok=False,
    )

    target_path = (
        target_dir
        / "workbook.xlsx"
    )

    target_path.write_bytes(content)

    sha256 = hashlib.sha256(
        content
    ).hexdigest()

    #
    # 立即驗證可否由 openpyxl 開啟，
    # 防止損壞或偽造的 ZIP 檔。
    #
    try:
        workbook = load_workbook(
            target_path,
            read_only=True,
            data_only=False,
            keep_links=False,
        )

        sheet_names = (
            workbook.sheetnames
        )

        workbook.close()

    except Exception as exc:
        target_path.unlink(
            missing_ok=True
        )

        target_dir.rmdir()

        raise XlsxStoreError(
            "Unable to open uploaded workbook: "
            f"{type(exc).__name__}: {exc}"
        ) from exc

    metadata = {
        "workbook_id": workbook_id,
        "original_filename": (
            safe_filename
        ),
        "content_type": content_type,
        "size_bytes": len(content),
        "sha256": sha256,
        "uploaded_at": utc_now_iso(),
        "source_file_id": source_file_id,
        "source_user_id": source_user_id,
        "source_chat_id": source_chat_id,
        "sheet_names": sheet_names,
    }

    metadata_path(
        workbook_id
    ).write_text(
        json.dumps(
            metadata,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    return metadata


def load_metadata(
    workbook_id: str,
) -> dict[str, Any]:
    workbook_id = validate_workbook_id(
        workbook_id
    )

    path = metadata_path(
        workbook_id
    )

    if not path.exists():
        raise XlsxStoreError(
            "Workbook not found"
        )

    return json.loads(
        path.read_text(
            encoding="utf-8"
        )
    )


def _serialized_value(
    value: Any,
) -> Any:
    if isinstance(
        value,
        (datetime,),
    ):
        return value.isoformat()

    if isinstance(
        value,
        (str, int, float, bool),
    ) or value is None:
        return value

    return str(value)


def inspect_xlsx_workbook(
    *,
    workbook_id: str,
) -> dict[str, Any]:
    workbook_id = validate_workbook_id(
        workbook_id
    )

    path = workbook_path(
        workbook_id
    )

    metadata = load_metadata(
        workbook_id
    )

    if not path.exists():
        raise XlsxStoreError(
            "Workbook file not found"
        )

    workbook = load_workbook(
        path,
        read_only=False,
        data_only=False,
        keep_links=False,
    )

    sheets: list[dict[str, Any]] = []

    for worksheet in workbook.worksheets:
        formula_count = 0
        populated_count = 0

        for row in worksheet.iter_rows():
            for cell in row:
                if cell.value is None:
                    continue

                populated_count += 1

                if (
                    isinstance(
                        cell.value,
                        str,
                    )
                    and cell.value.startswith("=")
                ):
                    formula_count += 1

        sheets.append({
            "name": worksheet.title,
            "state": worksheet.sheet_state,
            "max_row": worksheet.max_row,
            "max_column": (
                worksheet.max_column
            ),
            "populated_cell_count": (
                populated_count
            ),
            "formula_count": formula_count,
            "merged_ranges": [
                str(item)
                for item
                in worksheet.merged_cells.ranges
            ],
            "freeze_panes": (
                str(worksheet.freeze_panes)
                if worksheet.freeze_panes
                else None
            ),
            "auto_filter": (
                worksheet.auto_filter.ref
                if worksheet.auto_filter
                else None
            ),
            "hidden_rows": [
                index
                for index, dimension
                in worksheet.row_dimensions.items()
                if dimension.hidden
            ][:200],
            "hidden_columns": [
                key
                for key, dimension
                in worksheet.column_dimensions.items()
                if dimension.hidden
            ][:200],
        })

    workbook.close()

    return {
        "status": "ok",
        "workbook_id": workbook_id,
        "filename": metadata[
            "original_filename"
        ],
        "size_bytes": metadata[
            "size_bytes"
        ],
        "sha256": metadata[
            "sha256"
        ],
        "sheet_count": len(sheets),
        "sheets": sheets,
        "limitations": [
            "Formula expressions are preserved, "
            "but formulas are not recalculated "
            "by this inspection tool."
        ],
    }


def read_xlsx_range(
    *,
    workbook_id: str,
    sheet_name: str,
    cell_range: str,
    include_formulas: bool = True,
    include_styles: bool = False,
    max_cells: int = 2000,
) -> dict[str, Any]:
    workbook_id = validate_workbook_id(
        workbook_id
    )

    path = workbook_path(
        workbook_id
    )

    if not path.exists():
        raise XlsxStoreError(
            "Workbook not found"
        )

    min_col, min_row, max_col, max_row = (
        range_boundaries(cell_range)
    )

    requested_cells = (
        (max_col - min_col + 1)
        * (max_row - min_row + 1)
    )

    if requested_cells > max_cells:
        raise XlsxStoreError(
            f"Requested range contains "
            f"{requested_cells} cells; "
            f"maximum is {max_cells}"
        )

    workbook = load_workbook(
        path,
        read_only=False,
        data_only=not include_formulas,
        keep_links=False,
    )

    if sheet_name not in workbook.sheetnames:
        workbook.close()

        raise XlsxStoreError(
            f"Sheet not found: {sheet_name}"
        )

    worksheet = workbook[
        sheet_name
    ]

    rows: list[list[dict[str, Any]]] = []

    for row in worksheet.iter_rows(
        min_row=min_row,
        max_row=max_row,
        min_col=min_col,
        max_col=max_col,
    ):
        parsed_row: list[
            dict[str, Any]
        ] = []

        for cell in row:
            item: dict[str, Any] = {
                "coordinate": (
                    cell.coordinate
                ),
                "value": _serialized_value(
                    cell.value
                ),
                "data_type": (
                    cell.data_type
                ),
                "number_format": (
                    cell.number_format
                ),
            }

            if include_styles:
                item["style"] = {
                    "style_id": (
                        cell.style_id
                    ),
                    "font": {
                        "name": cell.font.name,
                        "size": cell.font.sz,
                        "bold": cell.font.bold,
                        "italic": (
                            cell.font.italic
                        ),
                        "color": (
                            cell.font.color.rgb
                            if (
                                cell.font.color
                                and cell.font.color.type
                                == "rgb"
                            )
                            else None
                        ),
                    },
                    "fill": {
                        "type": (
                            cell.fill.fill_type
                        ),
                        "fg_color": (
                            cell.fill.fgColor.rgb
                            if (
                                cell.fill.fgColor.type
                                == "rgb"
                            )
                            else None
                        ),
                    },
                    "alignment": {
                        "horizontal": (
                            cell.alignment.horizontal
                        ),
                        "vertical": (
                            cell.alignment.vertical
                        ),
                        "wrap_text": (
                            cell.alignment.wrap_text
                        ),
                    },
                }

            parsed_row.append(item)

        rows.append(parsed_row)

    workbook.close()

    return {
        "status": "ok",
        "workbook_id": workbook_id,
        "sheet_name": sheet_name,
        "range": cell_range,
        "row_count": len(rows),
        "column_count": (
            max_col - min_col + 1
        ),
        "cell_count": requested_cells,
        "include_formulas": (
            include_formulas
        ),
        "include_styles": (
            include_styles
        ),
        "rows": rows,
    }


def get_xlsx_sheet_layout(
    *,
    workbook_id: str,
    sheet_name: str,
) -> dict[str, Any]:
    workbook_id = validate_workbook_id(
        workbook_id
    )

    path = workbook_path(
        workbook_id
    )

    workbook = load_workbook(
        path,
        read_only=False,
        data_only=False,
        keep_links=False,
    )

    if sheet_name not in workbook.sheetnames:
        workbook.close()

        raise XlsxStoreError(
            f"Sheet not found: {sheet_name}"
        )

    worksheet = workbook[
        sheet_name
    ]

    column_widths = {
        key: dimension.width
        for key, dimension
        in worksheet.column_dimensions.items()
        if dimension.width is not None
    }

    row_heights = {
        str(key): dimension.height
        for key, dimension
        in worksheet.row_dimensions.items()
        if dimension.height is not None
    }

    result = {
        "status": "ok",
        "workbook_id": workbook_id,
        "sheet_name": sheet_name,
        "dimensions": {
            "max_row": worksheet.max_row,
            "max_column": (
                worksheet.max_column
            ),
        },
        "merged_ranges": [
            str(item)
            for item
            in worksheet.merged_cells.ranges
        ],
        "column_widths": column_widths,
        "row_heights": row_heights,
        "freeze_panes": (
            str(worksheet.freeze_panes)
            if worksheet.freeze_panes
            else None
        ),
        "print_settings": {
            "orientation": (
                worksheet.page_setup.orientation
            ),
            "paper_size": (
                worksheet.page_setup.paperSize
            ),
            "fit_to_width": (
                worksheet.page_setup.fitToWidth
            ),
            "fit_to_height": (
                worksheet.page_setup.fitToHeight
            ),
            "print_area": (
                str(worksheet.print_area)
                if worksheet.print_area
                else None
            ),
            "repeat_rows": (
                str(worksheet.print_title_rows)
                if worksheet.print_title_rows
                else None
            ),
            "repeat_columns": (
                str(
                    worksheet.print_title_cols
                )
                if worksheet.print_title_cols
                else None
            ),
        },
    }

    workbook.close()

    return result
