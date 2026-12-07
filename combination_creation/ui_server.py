"""
Local page with two actions:
  1. upload a sheet -> options JSON + rotate_config service/options
  2. start ./scripts/run_rotate.sh

    python combination_creation/ui_server.py
    open http://127.0.0.1:8765
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "combination_creation" / "Output"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.done import combination_id_of  # noqa: E402
UI_DIR = Path(__file__).resolve().parent / "ui"
UPLOAD_DIR = Path(__file__).resolve().parent / "Input" / "uploads"
CONFIG_PATH = ROOT / "scripts" / "rotate_config.json"
# 127.0.0.1 on the Mac. Inside Docker, compose sets UI_HOST=0.0.0.0
# so the published port can reach this process.
HOST = os.environ.get("UI_HOST", "127.0.0.1")
PORT = int(os.environ.get("UI_PORT", "8765"))

_lock = threading.Lock()
_state: dict = {
    "proc": None,
    "log": None,
    "note": "",
}


def _load_script1():
    path = Path(__file__).resolve().parent / "script1.py"
    spec = importlib.util.spec_from_file_location("script1", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _scrape_running() -> bool:
    proc = _state.get("proc")
    return proc is not None and proc.poll() is None


def _newest_log() -> Path | None:
    logs = sorted(
        (ROOT / "logs").glob("rotate_*.log"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    return logs[0] if logs else None


_RUN_LINE = re.compile(
    r"# profile=(\S+)\s+combo=(\S+)\s+service=(.*)"
)


def _status_file() -> Path:
    rel = "scripts/profile_status.json"
    if CONFIG_PATH.is_file():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cfg = None
        if isinstance(cfg, dict) and cfg.get("profile_status"):
            rel = str(cfg["profile_status"])
    path = Path(rel)
    return path if path.is_absolute() else ROOT / path


def _profile_status_rows() -> tuple[int, list[dict]]:
    path = _status_file()
    if not path.is_file():
        return 3, []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 3, []
    if not isinstance(data, dict):
        return 3, []
    try:
        days = int(data.get("cooldown_days") or 3)
    except (TypeError, ValueError):
        days = 3
    rows: list[dict] = []
    profiles = data.get("profiles")
    if not isinstance(profiles, dict):
        return days, rows
    for name, entry in profiles.items():
        if not isinstance(entry, dict):
            continue
        rows.append(
            {
                "name": str(name),
                "status": str(entry.get("status") or "active"),
                "last_service": str(entry.get("last_service") or ""),
                "last_combination": str(entry.get("last_combination") or ""),
                "last_success_at": str(entry.get("last_success_at") or ""),
                "last_captcha_at": str(entry.get("last_captcha_at") or ""),
                "eligible_after": str(entry.get("eligible_after") or ""),
            }
        )
    return days, rows


def _output_file() -> Path:
    """output.json path from rotate_config, else the repo default."""
    rel = "output.json"
    if CONFIG_PATH.is_file():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cfg = None
        if isinstance(cfg, dict) and str(cfg.get("output") or "").strip():
            rel = str(cfg["output"]).strip()
    path = Path(rel)
    return path if path.is_absolute() else ROOT / path


def _as_cost(value: object) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def output_dashboard() -> dict:
    """Summary of finished combinations in output.json for the results page."""
    path = _output_file()
    try:
        rel = path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        rel = str(path)
    payload: dict = {
        "file": rel,
        "updated_at": "",
        "ok": True,
        "totals": {
            "combinations": 0,
            "contractors": 0,
            "profiles": 0,
            "services": 0,
            "cost_usd": 0,
        },
        "by_profile": [],
        "runs": [],
    }
    if not path.is_file():
        return payload
    try:
        payload["updated_at"] = datetime.fromtimestamp(
            path.stat().st_mtime, timezone.utc
        ).isoformat()
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        payload["ok"] = False
        return payload

    services = data.get("services") if isinstance(data, dict) else None
    if not isinstance(services, dict):
        return payload

    by_name: dict[str, dict] = {}
    runs: list[dict] = []
    total_cost = 0.0

    for service_name, block in services.items():
        if not isinstance(block, dict):
            continue
        done = block.get("combinations_done")
        if not isinstance(done, dict):
            continue
        for combo_id, combo in done.items():
            if not isinstance(combo, dict):
                continue
            profile = str(combo.get("profile") or block.get("last_profile") or "")
            postal = str(combo.get("postal_code") or "")
            combo_label = combination_id_of(str(combo_id), combo)
            finished = str(combo.get("finished_at") or "")
            contractors = combo.get("extracted_contractors") or []
            if not isinstance(contractors, list):
                contractors = []
            locations: list[str] = []
            for contractor in contractors:
                if not isinstance(contractor, dict):
                    continue
                location = str(contractor.get("location") or "").strip()
                if location and location not in locations:
                    locations.append(location)
            cost = 0.0
            llm = combo.get("llm_cost")
            if isinstance(llm, dict):
                cost = _as_cost(llm.get("cost_usd"))
            total_cost += cost
            runs.append(
                {
                    "service": str(service_name),
                    "combination": combo_label,
                    "profile": profile,
                    "postal_code": postal,
                    "finished_at": finished,
                    "contractors": len(contractors),
                    "locations": locations,
                    "cost_usd": round(cost, 5),
                }
            )
            name = profile or "(unknown)"
            bucket = by_name.setdefault(
                name,
                {
                    "name": name,
                    "combinations": 0,
                    "contractors": 0,
                    "cost_usd": 0.0,
                    "last_finished_at": "",
                    "services": [],
                    "postal_codes": [],
                },
            )
            bucket["combinations"] += 1
            bucket["contractors"] += len(contractors)
            bucket["cost_usd"] += cost
            if finished > bucket["last_finished_at"]:
                bucket["last_finished_at"] = finished
            service = str(service_name)
            if service not in bucket["services"]:
                bucket["services"].append(service)
            if postal and postal not in bucket["postal_codes"]:
                bucket["postal_codes"].append(postal)

    runs.sort(key=lambda row: row["finished_at"], reverse=True)
    profiles = sorted(
        by_name.values(),
        key=lambda row: (-row["combinations"], row["name"]),
    )
    for row in profiles:
        row["cost_usd"] = round(row["cost_usd"], 5)

    payload["by_profile"] = profiles
    payload["runs"] = runs
    payload["totals"] = {
        "combinations": len(runs),
        "contractors": sum(row["contractors"] for row in runs),
        "profiles": len(profiles),
        "services": len({row["service"] for row in runs}),
        "cost_usd": round(total_cost, 5),
    }
    return payload


def _current_run() -> dict[str, str]:
    """Last profile/combo line the rotate script printed."""
    log = _state.get("log")
    if not log or not Path(log).is_file():
        newest = _newest_log()
        if newest is not None and _scrape_running():
            _state["log"] = str(newest)
            log = _state["log"]
    empty = {"profile": "", "combination": "", "service": ""}
    if not log or not Path(log).is_file():
        return empty
    try:
        raw = Path(log).read_bytes()[-80_000:]
    except OSError:
        return empty
    matches = _RUN_LINE.findall(raw.decode("utf-8", "replace"))
    if not matches:
        return empty
    profile, combination, service = matches[-1]
    return {
        "profile": profile,
        "combination": combination,
        "service": service.strip(),
    }


def _current_options_rel() -> str:
    if not CONFIG_PATH.is_file():
        return ""
    try:
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(cfg, dict):
        return ""
    return str(cfg.get("options") or "").strip()


def list_option_files() -> list[dict]:
    """JSON files in combination_creation/Output, newest first."""
    current = _current_options_rel()
    if not OUTPUT_DIR.is_dir():
        return []
    rows: list[dict] = []
    for path in OUTPUT_DIR.glob("*.json"):
        if not path.is_file():
            continue
        rel = path.resolve().relative_to(ROOT.resolve()).as_posix()
        updated = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
        rows.append(
            {
                "name": path.name,
                "path": rel,
                "updated_at": updated,
                "current": rel == current,
            }
        )
    rows.sort(key=lambda row: row["updated_at"], reverse=True)
    return rows


def _option_json_path(name: str) -> Path:
    safe = Path(name).name
    if safe != name or not safe.lower().endswith(".json"):
        raise ValueError("Choose a .json file in the Output folder")
    path = (OUTPUT_DIR / safe).resolve()
    if path.parent != OUTPUT_DIR.resolve() or not path.is_file():
        raise ValueError(f"File not found: {safe}")
    return path


def delete_option_file(name: str) -> dict:
    """Delete one options JSON. Clear rotate_config if it pointed at that file."""
    path = _option_json_path(name)
    rel = path.relative_to(ROOT.resolve()).as_posix()
    if _scrape_running() and rel == _current_options_rel():
        raise RuntimeError("This file is in use by the running scraper.")
    path.unlink()
    cleared = False
    if rel == _current_options_rel():
        update_rotate_config("", "", CONFIG_PATH)
        cleared = True
    return {"deleted": rel, "config_cleared": cleared}


def _keep_only_option_file(keep: Path) -> list[str]:
    """Leave only the options JSON just written."""
    removed: list[str] = []
    keep_resolved = keep.resolve()
    if not OUTPUT_DIR.is_dir():
        return removed
    for path in OUTPUT_DIR.glob("*.json"):
        if not path.is_file() or path.resolve() == keep_resolved:
            continue
        rel = path.resolve().relative_to(ROOT.resolve()).as_posix()
        path.unlink()
        removed.append(rel)
    return removed


def update_rotate_config(service: str, options_rel: str, config_path: Path) -> None:
    data = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{config_path} is not a JSON object")
    data["service"] = service
    data["options"] = options_rel
    config_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _process_tree(pid: int) -> list[int]:
    """pid plus every child, so Chrome started by the scraper is included."""
    found = [pid]
    try:
        out = subprocess.check_output(["pgrep", "-P", str(pid)], text=True)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return found
    for line in out.split():
        child = int(line)
        found.extend(pid_ for pid_ in _process_tree(child) if pid_ not in found)
    return found


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def stop_scrape() -> None:
    """Stop the scraper this page started, including Python and its Chrome.

    The rotate shell can exit on the first signal while ``app.main`` keeps
    running, so this does not return until those processes are gone.
    """
    proc = _state.get("proc")
    if proc is None:
        return
    targets: list[int] = []
    seen: set[int] = set()

    def add(pid: int) -> None:
        if pid in seen:
            return
        seen.add(pid)
        targets.append(pid)
        for child in _process_tree(pid):
            if child not in seen:
                seen.add(child)
                targets.append(child)

    add(proc.pid)
    for sig in (signal.SIGTERM, signal.SIGKILL):
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, sig)
            except (ProcessLookupError, PermissionError):
                pass
        for pid in list(targets):
            add(pid)
        for pid in targets:
            if _alive(pid):
                try:
                    os.kill(pid, sig)
                except (ProcessLookupError, PermissionError):
                    pass
        deadline = time.time() + 2
        while time.time() < deadline and any(_alive(pid) for pid in targets):
            time.sleep(0.1)
        if not any(_alive(pid) for pid in targets):
            break
    try:
        proc.wait(timeout=1)
    except subprocess.TimeoutExpired:
        pass


def start_rotate() -> subprocess.Popen:
    proc = subprocess.Popen(
        [str(ROOT / "scripts" / "run_rotate.sh")],
        cwd=ROOT,
        start_new_session=True,
    )
    _state["proc"] = proc
    _state["log"] = None
    return proc


def create_combinations(
    upload_path: Path,
    *,
    config_path: Path = CONFIG_PATH,
) -> dict:
    """Write the options JSON, keep only that file, and set rotate_config."""
    script1 = _load_script1()
    with _lock:
        if _scrape_running():
            raise RuntimeError(
                "A scrape is running. Wait for it to finish before creating a new options file."
            )
        result = script1.generate_options_file(upload_path)
        output: Path = result["output"]
        options_rel = output.resolve().relative_to(ROOT.resolve()).as_posix()
        removed = _keep_only_option_file(output)
        update_rotate_config(result["service_name"], options_rel, config_path)
        return {
            "service": result["service_name"],
            "service_url": result["service_url"],
            "options": options_rel,
            "combinations": result["combinations"],
            "config_updated": True,
            "removed": removed,
        }


def start_scrape() -> dict:
    """Start ./scripts/run_rotate.sh with the current rotate_config.json."""
    with _lock:
        if _scrape_running():
            raise RuntimeError(
                "A scrape is already running. Wait for it to finish."
            )
        if not CONFIG_PATH.is_file():
            raise RuntimeError(f"Missing {CONFIG_PATH}")
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        service = str(cfg.get("service") or "").strip()
        options = str(cfg.get("options") or "").strip()
        if not service or not options:
            raise RuntimeError(
                "Create combinations first — service and options are empty."
            )
        options_path = (ROOT / options).resolve()
        if not options_path.is_file():
            raise RuntimeError(f"Options file not found: {options}")
        start_rotate()
        return {
            "scrape_started": True,
            "service": service,
            "options": options,
        }


def _save_upload(filename: str, data: bytes) -> Path:
    safe = Path(filename).name
    safe = re.sub(r"[^A-Za-z0-9._\-\u3040-\u30ff\u4e00-\u9fff]+", "_", safe)
    if not safe.lower().endswith((".xlsx", ".xlsm", ".csv")):
        raise ValueError("Upload an .xlsx or .csv file")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = UPLOAD_DIR / safe
    path.write_bytes(data)
    return path


def _parse_multipart(body: bytes, content_type: str) -> dict[str, tuple[str, bytes]]:
    match = re.search(r"boundary=(?P<b>[^;]+)", content_type, flags=re.I)
    if not match:
        raise ValueError("Missing multipart boundary")
    boundary = match.group("b").strip().strip('"').encode()
    parts: dict[str, tuple[str, bytes]] = {}
    for chunk in body.split(b"--" + boundary):
        if b"Content-Disposition" not in chunk:
            continue
        header, _, data = chunk.partition(b"\r\n\r\n")
        if data.endswith(b"\r\n"):
            data = data[:-2]
        name_match = re.search(rb'name="([^"]+)"', header)
        if not name_match:
            continue
        name = name_match.group(1).decode("utf-8", "replace")
        file_match = re.search(rb'filename="([^"]*)"', header)
        filename = file_match.group(1).decode("utf-8", "replace") if file_match else ""
        parts[name] = (filename, data)
    return parts


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        path = urlparse(self.path).path
        code = str(args[1]) if len(args) > 1 else ""
        # The page polls these every 2s; keep the terminal for real actions.
        if path in {"/api/status", "/api/dashboard"} and code == "200":
            return
        print(f"[ui] {self.address_string()} {fmt % args}")

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(code, raw, "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/api/status":
            proc = _state.get("proc")
            running = proc is not None and proc.poll() is None
            days, profiles = _profile_status_rows()
            current = _current_run() if running else {
                "profile": "",
                "combination": "",
                "service": "",
            }
            self._json(
                200,
                {
                    "running": running,
                    "current": current,
                    "cooldown_days": days,
                    "profiles": profiles,
                    "options_files": list_option_files(),
                },
            )
            return

        if path == "/api/dashboard":
            self._json(200, output_dashboard())
            return

        if path in ("/", "/index.html"):
            file_path = UI_DIR / "index.html"
        elif path in ("/app.js", "/style.css"):
            file_path = UI_DIR / path.lstrip("/")
        else:
            self._json(404, {"error": "Not found"})
            return
        if not file_path.is_file():
            self._json(404, {"error": "Not found"})
            return
        kind = "text/html" if file_path.suffix == ".html" else (
            "text/css" if file_path.suffix == ".css" else "text/javascript"
        )
        self._send(200, file_path.read_bytes(), f"{kind}; charset=utf-8")

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            if path == "/api/generate":
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                parts = _parse_multipart(body, self.headers.get("Content-Type", ""))
                if "file" not in parts or not parts["file"][1]:
                    raise ValueError("Choose an .xlsx or .csv file")
                filename, data = parts["file"]
                saved = _save_upload(filename or "upload.xlsx", data)
                payload = create_combinations(saved)
            elif path == "/api/options/delete":
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length else b"{}"
                body = json.loads(raw.decode("utf-8") or "{}")
                if not isinstance(body, dict):
                    raise ValueError("Expected a JSON object")
                payload = delete_option_file(str(body.get("name") or ""))
            elif path == "/api/scrape":
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length:
                    self.rfile.read(length)
                payload = start_scrape()
            else:
                self._json(404, {"error": "Not found"})
                return
        except Exception as exc:  # noqa: BLE001 — show the message in the page
            self._json(400, {"error": str(exc)})
            return
        self._json(200, payload)



def main() -> None:
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as exc:
        if getattr(exc, "errno", None) == 48:
            print(f"Already running. Open http://{HOST}:{PORT}")
            print("Do not start a second copy. Ctrl+C the other terminal if you need to restart.")
            raise SystemExit(1) from exc
        raise
    def _on_stop(signum, _frame):
        print(f"\nSignal {signum}: stopping scraper...")
        stop_scrape()
        raise KeyboardInterrupt

    signal.signal(signal.SIGINT, _on_stop)
    signal.signal(signal.SIGTERM, _on_stop)
    shown = "127.0.0.1" if HOST in {"0.0.0.0", "::"} else HOST
    print(f"Open http://{shown}:{PORT}")
    print("Ctrl+C stops this page and the scraper it started.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        stop_scrape()
        print("Stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
