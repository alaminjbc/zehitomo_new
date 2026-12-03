"""
Build scraper combinations (JSON) from the boss management-sheet template.

Input : combination_creation/Input/Input_script1.xlsx
Sheet : combination_template

Sheet format (boss):
    Q1 | Q2 | ... | Qn | ... | location | COUNT | prefecture | ...

Rules:
  - Q columns are detected from the header (Q1, Q2, ...), so the sheet may
    have any number of questions. A Q column that is blank in every row
    (e.g. an unused Q5) is ignored.
  - A blank Q cell means "same as the previous row" (fill-forward,
    per column). Rows before the first complete answer row are skipped.
  - `location` is a numeric area id -> postal code is derived as
    7 digits NNN-NNNN (10010 -> 001-0010, 1000001 -> 100-0001).
  - Rows without a location are skipped. Duplicate
    (answers + postal_code) rows are written only once.

"For all services":
  The same template answers are copied to every service in
  question_types.json (all services, no option matching/filtering).
  Each service gets the combinations with its own question labels
  (by question position) and its own service_url, in the same format
  the scraper already uses (see Output/options_type_5_tokyo.json).
  If a service has fewer questions than the template, the extra steps
  fall back to the template header labels (Q1, Q2, ...).

Usage (from repo root):
    python combination_creation/script1.py
    python combination_creation/script1.py --max-rows 10
    python combination_creation/script1.py --service 民泊清掃
    python combination_creation/script1.py \
        --xlsx combination_creation/Input/Input_script1.xlsx \
        --sheet combination_template \
        --output combination_creation/Output/options_script1.json
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

DEFAULT_XLSX = HERE / "Input" / "Input_script1.xlsx"
DEFAULT_SHEET = "combination_template"
DEFAULT_QUESTION_TYPES = HERE / "question_types.json"
DEFAULT_OUTPUT = HERE / "Output" / "options_script1.json"

# ---------------------------------------------------------------------------
# Excel reading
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
    padded = digits.zfill(7)
    if len(padded) > 7:
        padded = padded[-7:]
    return f"{padded[:3]}-{padded[3:]}"


def read_template_rows(
    xlsx: Path,
    *,
    sheet_name: str = DEFAULT_SHEET,
    max_rows: int | None = None,
) -> tuple[list[str], list[dict[str, Any]]]:
    """
    Read the template sheet.

    Returns (q_headers, rows) where each row is
    {"answers": [...], "location_id": str, "postal_code": str}.
    answers already have fill-forward applied and blank Q columns removed.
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
        ws = wb[sheet_name]
        all_rows = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()

    if not all_rows:
        raise ValueError(f"Sheet {sheet_name!r} is empty")

    header = [_cell_str(v) for v in all_rows[0]]

    q_cols: list[int] = []
    q_headers: list[str] = []
    location_col: int | None = None
    for idx, name in enumerate(header):
        if name is None:
            continue
        if re.fullmatch(r"Q\d+", name, flags=re.IGNORECASE):
            q_cols.append(idx)
            q_headers.append(name)
        elif name.strip().lower() == "location":
            location_col = idx

    if not q_cols:
        raise ValueError(f"No Q1/Q2/... columns found in header: {header}")
    if location_col is None:
        raise ValueError(f"No 'location' column found in header: {header}")

    # Raw answer values per data row (before fill-forward).
    raw: list[tuple[list[str | None], str | None]] = []
    for row in all_rows[1:]:
        answers = [
            _cell_str(row[i]) if i < len(row) else None for i in q_cols
        ]
        location = (
            _location_str(row[location_col])
            if location_col < len(row)
            else None
        )
        if location is None and all(a is None for a in answers):
            continue  # fully blank spacer row
        raw.append((answers, location))

    # Drop Q columns that are blank in every row (e.g. unused Q5),
    # but only trailing ones — a blank middle column is a sheet error.
    used = [
        any(answers[i] is not None for answers, _ in raw)
        for i in range(len(q_cols))
    ]
    while used and not used[-1]:
        used.pop()
    if not all(used):
        blank = [q_headers[i] for i, u in enumerate(used) if not u]
        raise ValueError(
            f"Question column(s) {blank} are blank in every row but a "
            "later Q column is filled. Fill them or remove them."
        )
    q_headers = q_headers[: len(used)]

    # Fill-forward: a blank Q cell follows the previous row (per column).
    rows: list[dict[str, Any]] = []
    seen: set[tuple[tuple[str, ...], str]] = set()
    prev: list[str | None] = [None] * len(used)
    skipped_incomplete = 0
    skipped_no_location = 0
    skipped_duplicate = 0

    for answers, location in raw:
        filled: list[str | None] = []
        for i in range(len(used)):
            if answers[i] is not None:
                prev[i] = answers[i]
            filled.append(prev[i])

        if location is None:
            skipped_no_location += 1
            continue
        if any(a is None for a in filled):
            # Before the first row that fills every Q — nothing to follow yet.
            skipped_incomplete += 1
            continue

        try:
            postal = location_to_postal(location)
        except ValueError:
            skipped_no_location += 1
            continue

        answers_done = [str(a) for a in filled]
        key = (tuple(answers_done), postal)
        if key in seen:
            skipped_duplicate += 1
            continue
        seen.add(key)

        rows.append(
            {
                "answers": answers_done,
                "location_id": location,
                "postal_code": postal,
            }
        )
        if max_rows is not None and len(rows) >= max_rows:
            break

    print(f"Template  : {sheet_name} @ {xlsx.name}")
    print(f"Questions : {', '.join(q_headers)} ({len(q_headers)})")
    print(
        f"Rows      : {len(rows)} combinations "
        f"(skipped: {skipped_incomplete} incomplete, "
        f"{skipped_no_location} no-location, "
        f"{skipped_duplicate} duplicate)"
    )
    return q_headers, rows


# ---------------------------------------------------------------------------
# Services (question labels / options / URL per service)
# ---------------------------------------------------------------------------

def load_services(path: Path = DEFAULT_QUESTION_TYPES) -> dict[str, dict]:
    """service_name -> {service_url, steps:[{label, options}]} (no postal)."""
    if not path.exists() or path.stat().st_size == 0:
        raise FileNotFoundError(
            f"question types not found: {path}\n"
            "Run: python combination_creation/catalog_question_types.py"
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    services = data.get("services") if isinstance(data, dict) else None
    if not isinstance(services, dict) or not services:
        raise ValueError(f"No services in {path}")

    result: dict[str, dict] = {}
    for name, block in services.items():
        if not isinstance(block, dict):
            continue
        steps = [
            {
                "label": str(s.get("label") or ""),
                "options": [str(o) for o in (s.get("options") or [])],
            }
            for s in (block.get("steps") or [])
            if isinstance(s, dict) and "郵便番号" not in str(s.get("label") or "")
        ]
        result[str(name)] = {
            "service_url": str(block.get("service_url") or ""),
            "steps": steps,
        }
    return result


def build_options(
    rows: list[dict[str, Any]],
    services: dict[str, dict],
    *,
    q_headers: list[str] | None = None,
    only_services: list[str] | None = None,
) -> dict[str, Any]:
    """
    Copy the same template answers to every service.

    Labels come from each service's own questions (same position);
    if a service has fewer questions than the template, fall back to
    the template header labels (Q1, Q2, ...).
    """
    payload: dict[str, Any] = {}
    names = only_services if only_services else list(services.keys())

    for name in names:
        block = services.get(name)
        if block is None:
            print(f"  ! service not in question_types.json: {name}")
            continue
        steps_meta = block["steps"]

        service: dict[str, Any] = {"service_url": block["service_url"]}
        for count, row in enumerate(rows, start=1):
            answers = row["answers"]
            steps = []
            for i, answer in enumerate(answers):
                if i < len(steps_meta) and steps_meta[i]["label"]:
                    label = steps_meta[i]["label"]
                elif q_headers and i < len(q_headers):
                    label = q_headers[i]
                else:
                    label = f"Q{i + 1}"
                steps.append({"label": label, "select": answer})
            service[f"combination{count}"] = {
                "steps": steps,
                "postal_code": row["postal_code"],
            }

        if len(service) > 1:
            payload[name] = service
            if only_services:
                print(
                    f"  {name}: {len(rows)} combinations "
                    f"({block['service_url']})"
                )

    return payload


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Build options JSON from the boss combination_template sheet, "
            "copying the same answers to all services."
        )
    )
    parser.add_argument("--xlsx", type=Path, default=DEFAULT_XLSX,
                        help="Input management sheet (.xlsx)")
    parser.add_argument("--sheet", default=DEFAULT_SHEET,
                        help="Template sheet name (default: combination_template)")
    parser.add_argument("--question-types", type=Path,
                        default=DEFAULT_QUESTION_TYPES,
                        help="question_types.json with per-service labels/options")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT,
                        help="Output options JSON")
    parser.add_argument("--service", action="append", dest="services",
                        default=None, metavar="NAME",
                        help="Only build this service (repeatable). "
                             "Default: all services")
    parser.add_argument("--max-rows", type=int, default=None,
                        help="Optional cap on template rows / combinations")
    return parser.parse_args()


def _ensure_openpyxl_or_reexec() -> None:
    """Same conda fallback as build_options_from_type5.py."""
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

    q_headers, rows = read_template_rows(
        args.xlsx, sheet_name=args.sheet, max_rows=args.max_rows
    )
    if not rows:
        raise SystemExit("No combinations parsed — check the template sheet.")

    services = load_services(args.question_types)
    print(f"Services  : {len(services)} in {args.question_types.name}")

    payload = build_options(
        rows, services, q_headers=q_headers, only_services=args.services
    )
    if not payload:
        raise SystemExit("No services built — check question_types.json.")

    total = sum(
        1
        for block in payload.values()
        for key in block
        if key.startswith("combination")
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=4) + "\n",
        encoding="utf-8",
    )
    print(
        f"Wrote     : {args.output.resolve()} "
        f"({len(payload)} services, {total} combinations)"
    )


if __name__ == "__main__":
    main()
