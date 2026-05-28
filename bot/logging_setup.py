from __future__ import annotations

import json
import logging
import sys
import threading
import time
from pathlib import Path
from typing import Any

_thread_file_handlers: dict[int, logging.Handler] = {}


class _ThreadFilter(logging.Filter):
    def __init__(self, thread_id: int) -> None:
        super().__init__()
        self._thread_id = thread_id

    def filter(self, record: logging.LogRecord) -> bool:
        return record.thread == self._thread_id


def _formatter() -> logging.Formatter:
    return logging.Formatter(
        "%(asctime)s %(levelname)s [%(threadName)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def setup_console_logging(verbose: bool = False) -> None:
    """Console only — call once at process start."""
    level = logging.DEBUG if verbose else logging.INFO
    root = logging.getLogger()
    root.setLevel(level)
    fmt = _formatter()
    if not any(isinstance(h, logging.StreamHandler) for h in root.handlers):
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        root.addHandler(sh)
    for h in root.handlers:
        if isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler):
            h.setLevel(level)


def attach_file_log(
    log_path: Path,
    *,
    verbose: bool = False,
    thread_only: bool = False,
) -> None:
    """Append logs to a file. In compare mode use thread_only=True per worker."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    tid = threading.get_ident()
    if thread_only and tid in _thread_file_handlers:
        return

    level = logging.DEBUG if verbose else logging.INFO
    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setLevel(level)
    fh.setFormatter(_formatter())
    if thread_only:
        fh.addFilter(_ThreadFilter(tid))
        _thread_file_handlers[tid] = fh

    root = logging.getLogger()
    root.setLevel(min(root.level, level) if root.level else level)
    root.addHandler(fh)
    logging.getLogger(__name__).info("лог-файл: %s", log_path.resolve())


def write_run_manifest(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"written_at": time.time(), **payload}
    path.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")


def append_compare_summary(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"finished_at": time.time(), "rows": rows}
    path.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
