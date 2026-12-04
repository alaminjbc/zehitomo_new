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
    per column).
  - A row's question count is per row: it is the number of Q values
    the row has after fill-forward. Trailing Q columns that no row so
    far has filled do not count for that row, so one sheet can mix
    e.g. 4-question rows (values up to Q4) and 6-question rows
    (values up to Q6). A row with a blank in the middle of its filled
    range is skipped as incomplete.
  - `location` is a numeric area id -> postal code is derived as
    7 digits NNN-NNNN (10010 -> 001-0010, 1000001 -> 100-0001).
  - Rows without a location are skipped. Duplicate
    (answers + postal_code) rows are written only once.

Matching (against question_types.json):
  Take one template row: the header gives the question count
  (Q1, Q2, ..., Qn) and the row gives one answer value per question.
  A service MATCHES that row only when both are true:
    1. the service has exactly n questions (the postal-code step in
       question_types.json is not counted as a question), and
    2. every answer value is one of the options of the service's
       question at the same position (Q1 answer in question 1's
       options, Q2 answer in question 2's options, ...).

Output format (grouped by combination, one entry per template row):
  {
    "combination1": {
      "steps": [{"select": "..."}, {"select": "..."}, ...],
      "target_services": [
        {"service_name": "...", "service_url": "/home/..."},
        ... every service that matched this row ...
      ],
      "postal_code": "001-0010"        (from the row's `location`)
    },
    "combination2": { ... }
  }
  `steps` carry only the `select` values (no labels) and are shared
  by all target services: the scraper's prompt is label-free and
  matches the select values on screen in order (Q1, Q2, ...).
  Rows that match no service are skipped (reported on stdout).

  Example (current sheet, header Q1..Q6): the first rows have values
  only up to Q4 (戸建タイプ / 可能な限り早く / 1R/1K/1DK/1LDK /
  駐車場あり（無料）), so they are 4-question rows and match
  ハウスクリーニング, 民泊清掃 and 空室クリーニング — combination1
  lists those 3 as target_services. The row at location 10014 has
  values up to Q6, so it is a 6-question row and matches only
  グリストラップ清掃.

Usage (from repo root):
    python combination_creation/script1.py
    python combination_creation/script1.py --first-row   # only row 1 (test)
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
DEFAULT_QUESTION_TYPES = HERE / "Input" / "question_types.json"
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

        # Per-row answer count: trailing Q columns not filled yet (in
        # this or any previous row) do not count for this row. A blank
        # inside the filled range means the row cannot be answered yet.
        last_filled = max(
            (i for i, a in enumerate(filled) if a is not None), default=-1
        )
        filled = filled[: last_filled + 1]
        if not filled or any(a is None for a in filled):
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
        f"Rows      : {len(rows)} template rows "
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


def _normalize(text: Any) -> str:
    """Collapse whitespace so sheet/service spacing differences still match."""
    return " ".join(str(text or "").split())


def match_service(
    answers: list[str], steps_meta: list[dict[str, Any]]
) -> list[str] | None:
    """
    Return the service's matched option texts for `answers`, or None.

    A service matches only when it has exactly as many questions as
    there are answers, and each answer is an option of the question at
    the same position. Callers use None vs. a list as the match test;
    the grouped output writes the row's own answer values as steps.
    """
    if len(steps_meta) != len(answers):
        return None
    selects: list[str] = []
    for answer, step in zip(answers, steps_meta):
        want = _normalize(answer)
        matched = next(
            (opt for opt in step["options"] if _normalize(opt) == want),
            None,
        )
        if matched is None:
            return None
        selects.append(matched)
    return selects


def build_options(
    rows: list[dict[str, Any]],
    services: dict[str, dict],
    *,
    q_headers: list[str] | None = None,
    only_services: list[str] | None = None,
) -> dict[str, Any]:
    """
    Build one combination per template row, grouped by row.

    Each combination holds the row's answers as label-free steps
    (only `select` values, in Q1, Q2, ... order), every service that
    matched the row as `target_services`, and the row's postal code.
    Rows with no matching service are skipped.
    """
    names = only_services if only_services else list(services.keys())
    candidates: list[tuple[str, dict]] = []
    for name in names:
        block = services.get(name)
        if block is None:
            print(f"  ! service not in question_types.json: {name}")
            continue
        candidates.append((name, block))

    payload: dict[str, Any] = {}
    per_service: dict[str, int] = {}
    skipped_rows = 0
    for row in rows:
        targets: list[dict[str, str]] = []
        for name, block in candidates:
            if match_service(row["answers"], block["steps"]) is None:
                continue
            targets.append(
                {
                    "service_name": name,
                    "service_url": block["service_url"],
                }
            )
            per_service[name] = per_service.get(name, 0) + 1

        if not targets:
            skipped_rows += 1
            continue

        steps = [{"select": answer} for answer in row["answers"]]
        payload[f"combination{len(payload) + 1}"] = {
            "steps": steps,
            "target_services": targets,
            "postal_code": row["postal_code"],
        }

    for name, count in per_service.items():
        print(f"  {name}: matched {count} row(s)")
    print(
        f"Matched   : {len(per_service)} of {len(candidates)} services "
        f"matched at least one row; "
        f"{skipped_rows} row(s) matched no service"
    )
    return payload


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Build options JSON from the boss combination_template sheet: "
            "one combination per row, listing every service whose "
            "questions match that row's answers (same count, same "
            "position) as target_services."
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
                        help="Only consider this service as a target "
                             "(repeatable). Default: all services")
    parser.add_argument("--max-rows", type=int, default=None,
                        help="Optional cap on template rows / combinations")
    parser.add_argument("--first-row", action="store_true",
                        help="Only use the first template row "
                             "(same as --max-rows 1; handy for testing)")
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
        args.xlsx,
        sheet_name=args.sheet,
        max_rows=1 if args.first_row else args.max_rows,
    )
    if not rows:
        raise SystemExit("No combinations parsed — check the template sheet.")

    services = load_services(args.question_types)
    print(f"Services  : {len(services)} in {args.question_types.name}")

    payload = build_options(
        rows, services, q_headers=q_headers, only_services=args.services
    )
    if not payload:
        raise SystemExit(
            "No service matched any template row — check the answers "
            "against question_types.json."
        )

    target_services = {
        target["service_name"]
        for combo in payload.values()
        for target in combo.get("target_services", [])
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=4) + "\n",
        encoding="utf-8",
    )
    print(
        f"Wrote     : {args.output.resolve()} "
        f"({len(payload)} combinations, "
        f"{len(target_services)} target services)"
    )


if __name__ == "__main__":
    main()
