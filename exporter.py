# exporter.py
from datetime import datetime
from pathlib import Path
import openpyxl
from config import BACKUPS_DIR


def _sanitize_sheet_title(title: str) -> str:
    invalid_chars = ['\\', '/', '?', '*', ':', '[', ']']
    cleaned = "".join("_" if ch in invalid_chars else ch for ch in title)
    return (cleaned or "Sheet")[:31]


def export_result_to_xlsx(
    headers: list[str],
    rows: list[tuple],
    prefix: str = "query",
    sheet_name: str = "Result",
) -> Path:
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    out_path = Path(BACKUPS_DIR) / f"{prefix}_{stamp}.xlsx"

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = _sanitize_sheet_title(sheet_name)

    if headers:
        ws.append(list(headers))
    for r in rows:
        ws.append([str(item) if item is not None else "" for item in r])

    wb.save(out_path)
    return out_path


def export_all_tables_to_xlsx(tables_data: dict[str, tuple[list[str], list[tuple]]]) -> Path:
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    out_path = Path(BACKUPS_DIR) / f"database_{stamp}.xlsx"

    wb = openpyxl.Workbook()
    default_sheet = wb.active
    first_sheet = True

    for table_name, (headers, rows) in tables_data.items():
        title = _sanitize_sheet_title(table_name)
        if first_sheet:
            ws = default_sheet
            ws.title = title
            first_sheet = False
        else:
            ws = wb.create_sheet(title=title)

        if headers:
            ws.append(list(headers))
        for r in rows:
            ws.append([str(item) if item is not None else "" for item in r])

    wb.save(out_path)
    return out_path

