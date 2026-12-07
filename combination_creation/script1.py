"""
Build options.json for ONE service from the boss's fixed sheet format.

Input : combination_creation/Input/input_script_final.xlsx
Sheet : combination_type_2  (default)

Sheet format (boss):
    Row 1 : service_url | https://www.zehitomo.com/home/...
    Row 2 : Q1 | Q2 | ... | Qn | ... | location | COUNT | ...
    Row 3+: answer values for Q1..Qn, blank = same as previous row
            (fill-forward), plus a location id.

Output (same shape as combination_creation/options.json):
    {
      "サービス名": {
        "service_url": "/home/...",
        "combination1": {
          "steps": [
            {"label": "...", "select": "..."},
            ...
            {"label": "郵便番号を入力して「プロを見る」", "select": "001-0010"}
          ],
          "postal_code": "001-0010"
        },
        "combination2": { ... }
      }
    }

The service name and question labels come from question_types.json
(looked up by the service_url path). If a label is missing for a
step, the sheet header (Q1, Q2, ...) is used.

Output file name (default):
    combination_creation/Output/{日本語サービス名}_{english-url-slug}.json
    Example: エアコンクリーニング_air-conditioner-cleaner.json

Usage (from repo root):
    python combination_creation/script1.py
    python combination_creation/ui_server.py   # upload page
    python combination_creation/script1.py --max-rows 5
    python combination_creation/script1.py \
        --xlsx combination_creation/Input/input_script_final.xlsx \
        --sheet combination_type_2 \
        --output combination_creation/Output/custom_name.json
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent

DEFAULT_XLSX = HERE / "Input" / "input_script_final.xlsx"
DEFAULT_SHEET = "combination_type_2"
DEFAULT_QUESTION_TYPES = HERE / "Input" / "question_types" / "question_types.json"
DEFAULT_OUTPUT_DIR = HERE / "Output"
POSTAL_LABEL = "郵便番号を入力して「プロを見る」"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _cell_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def _location_str(value: Any) -> str | None:
    text = _cell_str(value)
    if text is None:
        return None
    if text.endswith(".0"):  # Excel reads 10010 as 10010.0
        text = text[:-2]
    return text


def location_to_postal(location: Any) -> str:
    """10010 -> '001-0010', 1000001 -> '100-0001'."""
    digits = "".join(ch for ch in str(location) if ch.isdigit())
    if not digits:
        raise ValueError(f"location has no digits: {location!r}")
    padded = digits.zfill(7)[-7:]
    return f"{padded[:3]}-{padded[3:]}"


def service_path(url: str) -> str:
    """Full Zehitomo URL or path -> '/home/...' path."""
    text = (url or "").strip()
    if not text:
        return ""
    if text.startswith("http://") or text.startswith("https://"):
        path = urlparse(text).path or ""
    else:
        path = text
    if path and not path.startswith("/"):
        path = "/" + path
    return path.rstrip("/") or path


def english_slug(url_path: str) -> str:
    """Last path segment: /home/.../air-conditioner-cleaner -> air-conditioner-cleaner."""
    slug = (url_path or "").rstrip("/").rsplit("/", 1)[-1]
    return slug or "service"


def default_output_path(service_name: str, url_path: str) -> Path:
    """Output/{日本語名}_{english-slug}.json"""
    safe_jp = re.sub(r'[\\/:*?"<>|]+', "_", service_name).strip() or "service"
    return DEFAULT_OUTPUT_DIR / f"{safe_jp}_{english_slug(url_path)}.json"



# ---------------------------------------------------------------------------
# Excel reading (fixed boss format)
# ---------------------------------------------------------------------------

def read_sheet(
    xlsx: Path,
    *,
    sheet_name: str = DEFAULT_SHEET,
    max_rows: int | None = None,
) -> tuple[str, list[str], list[dict[str, Any]]]:
    """
    Read the fixed-format sheet.

    Returns (service_url_path, q_headers, rows) where each row is
    {"answers": [...], "postal_code": str}.
    """
    from openpyxl import load_workbook

    if not xlsx.exists():
        raise FileNotFoundError(f"Excel not found: {xlsx}")

    wb = load_workbook(xlsx, read_only=True, data_only=True)
    try:
        if sheet_name not in wb.sheetnames:
            raise KeyError(
                f"Sheet {sheet_name!r} not in {xlsx.name}. "
                f"Available: {', '.join(wb.sheetnames)}"
            )
        rows_raw = list(wb[sheet_name].iter_rows(values_only=True))
    finally:
        wb.close()

    if len(rows_raw) < 3:
        raise ValueError(
            f"Sheet {sheet_name!r} needs at least 3 rows "
            "(service_url, header, one data row)"
        )

    # Row 1: service_url | <url>
    meta = [_cell_str(v) for v in rows_raw[0]]
    if not meta or (meta[0] or "").lower() != "service_url":
        raise ValueError(
            f"Row 1 must start with 'service_url', got: {rows_raw[0]!r}"
        )
    url_path = service_path(meta[1] or "")
    if not url_path:
        raise ValueError("Row 1 has empty service_url value")

    # Row 2: Q1 Q2 ... Qn ... location ...
    header = [_cell_str(v) for v in rows_raw[1]]
    q_cols: list[int] = []
    q_headers: list[str] = []
    location_col: int | None = None
    for idx, name in enumerate(header):
        if name is None:
            continue
        if re.fullmatch(r"Q\d+", name, flags=re.IGNORECASE):
            q_cols.append(idx)
            q_headers.append(name.upper())
        elif name.lower() == "location":
            location_col = idx

    if not q_cols:
        raise ValueError(f"No Q1/Q2/... columns in row 2: {header}")
    if location_col is None:
        raise ValueError(f"No 'location' column in row 2: {header}")

    # Drop trailing Q columns that are blank in every data row.
    data_rows = rows_raw[2:]
    used = [
        any(
            i < len(row) and _cell_str(row[i]) is not None
            for row in data_rows
        )
        for i in q_cols
    ]
    while used and not used[-1]:
        used.pop()
    if not used:
        raise ValueError("All Q columns are blank in every data row")
    if not all(used):
        blank = [q_headers[i] for i, ok in enumerate(used) if not ok]
        raise ValueError(
            f"Question column(s) {blank} are blank in every row but a "
            "later Q column is filled. Fill them or remove them."
        )
    q_cols = q_cols[: len(used)]
    q_headers = q_headers[: len(used)]

    # Fill-forward answers; skip incomplete / no-location / duplicate rows.
    rows: list[dict[str, Any]] = []
    seen: set[tuple[tuple[str, ...], str]] = set()
    prev: list[str | None] = [None] * len(q_cols)
    skipped_incomplete = 0
    skipped_no_location = 0
    skipped_duplicate = 0

    for row in data_rows:
        filled: list[str | None] = []
        for i, col in enumerate(q_cols):
            value = _cell_str(row[col]) if col < len(row) else None
            if value is not None:
                prev[i] = value
            filled.append(prev[i])

        location = (
            _location_str(row[location_col])
            if location_col < len(row)
            else None
        )
        if location is None and all(a is None for a in filled):
            continue  # fully blank spacer
        if location is None:
            skipped_no_location += 1
            continue
        if any(a is None for a in filled):
            skipped_incomplete += 1
            continue

        try:
            postal = location_to_postal(location)
        except ValueError:
            skipped_no_location += 1
            continue

        answers = [str(a) for a in filled]
        key = (tuple(answers), postal)
        if key in seen:
            skipped_duplicate += 1
            continue
        seen.add(key)

        rows.append({"answers": answers, "postal_code": postal})
        if max_rows is not None and len(rows) >= max_rows:
            break

    print(f"Sheet     : {sheet_name} @ {xlsx.name}")
    print(f"Service URL: {url_path}")
    print(f"Questions : {', '.join(q_headers)} ({len(q_headers)})")
    print(
        f"Rows      : {len(rows)} "
        f"(skipped: {skipped_incomplete} incomplete, "
        f"{skipped_no_location} no-location, "
        f"{skipped_duplicate} duplicate)"
    )
    return url_path, q_headers, rows


# ---------------------------------------------------------------------------
# question_types.json → service name + labels
# ---------------------------------------------------------------------------

def lookup_service(
    question_types: Path, url_path: str
) -> tuple[str, list[str]]:
    """
    Find the service by URL path.

    Returns (service_name, question_labels_without_postal).
    Falls back to the last URL segment as the name if not found.
    """
    labels: list[str] = []
    name = url_path.rstrip("/").rsplit("/", 1)[-1] or url_path

    if not question_types.exists() or question_types.stat().st_size == 0:
        print(f"  ! {question_types.name} missing — using name {name!r}")
        return name, labels

    data = json.loads(question_types.read_text(encoding="utf-8"))
    services = data.get("services") if isinstance(data, dict) else None
    if not isinstance(services, dict):
        print(f"  ! no services in {question_types.name} — using name {name!r}")
        return name, labels

    want = service_path(url_path)
    for svc_name, block in services.items():
        if not isinstance(block, dict):
            continue
        if service_path(str(block.get("service_url") or "")) != want:
            continue
        labels = [
            str(s.get("label") or "")
            for s in (block.get("steps") or [])
            if isinstance(s, dict)
            and "郵便番号" not in str(s.get("label") or "")
        ]
        return str(svc_name), labels

    print(f"  ! URL not in {question_types.name} — using name {name!r}")
    return name, labels


# ---------------------------------------------------------------------------
# Build options.json for one service
# ---------------------------------------------------------------------------

def build_options(
    *,
    service_name: str,
    service_url: str,
    q_headers: list[str],
    labels: list[str],
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """One service → options.json shape."""
    service: dict[str, Any] = {"service_url": service_url}

    for count, row in enumerate(rows, start=1):
        steps = []
        for i, answer in enumerate(row["answers"]):
            if i < len(labels) and labels[i]:
                label = labels[i]
            elif i < len(q_headers):
                label = q_headers[i]
            else:
                label = f"Q{i + 1}"
            steps.append({"label": label, "select": answer})
        steps.append({"label": POSTAL_LABEL, "select": row["postal_code"]})
        service[f"combination{count}"] = {
            "steps": steps,
            "postal_code": row["postal_code"],
        }

    return {service_name: service}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def find_service_sheet(xlsx: Path) -> str:
    """First sheet whose A1 is service_url."""
    from openpyxl import load_workbook

    wb = load_workbook(xlsx, read_only=True, data_only=True)
    try:
        for name in wb.sheetnames:
            first = next(wb[name].iter_rows(max_row=1, values_only=True), None)
            if first and str(first[0] or "").strip().lower() == "service_url":
                return name
    finally:
        wb.close()
    raise ValueError(
        f"No sheet in {xlsx.name} has 'service_url' in cell A1"
    )


def csv_to_xlsx(csv_path: Path, xlsx_path: Path) -> None:
    import csv
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "upload"
    with csv_path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.reader(handle):
            ws.append(row)
    wb.save(xlsx_path)


def generate_options_file(
    source: Path,
    *,
    sheet_name: str | None = None,
    max_rows: int | None = None,
    question_types: Path | None = None,
    output: Path | None = None,
) -> dict[str, Any]:
    """
    Build options JSON for one sheet.

    .csv is converted to the same row layout as the xlsx.
    sheet_name=None picks the sheet whose first cell is service_url.
    """
    import tempfile

    question_types = question_types or DEFAULT_QUESTION_TYPES
    suffix = source.suffix.lower()
    temp_xlsx: Path | None = None
    try:
        if suffix == ".csv":
            handle = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False)
            handle.close()
            temp_xlsx = Path(handle.name)
            csv_to_xlsx(source, temp_xlsx)
            work = temp_xlsx
            sheet = "upload"
        elif suffix in {".xlsx", ".xlsm"}:
            work = source
            sheet = sheet_name or find_service_sheet(source)
        else:
            raise ValueError("Upload an .xlsx or .csv file")

        url_path, q_headers, rows = read_sheet(
            work, sheet_name=sheet, max_rows=max_rows
        )
    finally:
        if temp_xlsx is not None:
            temp_xlsx.unlink(missing_ok=True)

    if not rows:
        raise ValueError("No combinations parsed — check the sheet.")

    service_name, labels = lookup_service(question_types, url_path)
    print(f"Service   : {service_name}")
    if labels and len(labels) != len(q_headers):
        print(
            f"  ! question_types has {len(labels)} questions, "
            f"sheet has {len(q_headers)} — falling back to Q headers "
            "where labels run out"
        )

    payload = build_options(
        service_name=service_name,
        service_url=url_path,
        q_headers=q_headers,
        labels=labels,
        rows=rows,
    )
    out = output or default_output_path(service_name, url_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(payload, ensure_ascii=False, indent=4) + "\n",
        encoding="utf-8",
    )
    print(
        f"Wrote     : {out.resolve()} "
        f"(1 service, {len(rows)} combinations)"
    )
    return {
        "service_name": service_name,
        "service_url": url_path,
        "output": out,
        "combinations": len(rows),
        "questions": len(q_headers),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Build options.json for one service from the fixed "
            "service_url + Q1..Qn sheet format."
        )
    )
    parser.add_argument("--xlsx", type=Path, default=DEFAULT_XLSX,
                        help="Input Excel (.xlsx)")
    parser.add_argument("--sheet", default=DEFAULT_SHEET,
                        help=f"Sheet name (default: {DEFAULT_SHEET})")
    parser.add_argument("--question-types", type=Path,
                        default=DEFAULT_QUESTION_TYPES,
                        help="question_types.json (service name + labels)")
    parser.add_argument("--output", type=Path, default=None,
                        help="Output options JSON (default: "
                             "Output/{日本語名}_{english-slug}.json)")
    parser.add_argument("--max-rows", type=int, default=None,
                        help="Optional cap on combinations")
    return parser.parse_args()


def _ensure_openpyxl_or_reexec() -> None:
    try:
        import openpyxl  # noqa: F401
        return
    except ImportError:
        pass

    import os
    import sys

    candidates = [
        Path("/opt/miniconda3/envs/zehitomo/bin/python"),
        Path(os.environ["CONDA_PREFIX"]) / "bin" / "python"
        if os.environ.get("CONDA_PREFIX")
        else None,
    ]
    for candidate in candidates:
        if candidate is None or not candidate.is_file():
            continue
        if candidate.resolve() == Path(sys.executable).resolve():
            continue
        print(f"openpyxl missing in {sys.executable}")
        print(f"Re-running with {candidate}", flush=True)
        os.execv(str(candidate), [str(candidate), *sys.argv])

    print("Missing openpyxl for this Python interpreter.")
    print(f"Install into THIS env: {sys.executable} -m pip install openpyxl")
    raise SystemExit(1)


def main() -> None:
    _ensure_openpyxl_or_reexec()
    args = parse_args()
    generate_options_file(
        args.xlsx,
        sheet_name=args.sheet,
        max_rows=args.max_rows,
        question_types=args.question_types,
        output=args.output,
    )


if __name__ == "__main__":
    main()
