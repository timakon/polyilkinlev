from __future__ import annotations

import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _find_summary(prefix: str, log_dir: Path) -> Path | None:
    matches = sorted(log_dir.glob(f"{prefix}_*_summary.json"), reverse=True)
    return matches[0] if matches else None


def _load_manifest_for_summary(summary_path: Path) -> dict[str, Any] | None:
    name = summary_path.name.replace("_summary.json", "_manifest.json")
    manifest = summary_path.parent / name
    if manifest.exists():
        return json.loads(manifest.read_text(encoding="utf-8"))
    return None


def load_compare_summary(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("rows") or []
    rows.sort(key=lambda r: float(r.get("latency_sec", r.get("latency", "0").rstrip("s"))))
    return data, rows


def export_compare_table(
    summary_path: Path,
    out_dir: Path,
    *,
    title: str | None = None,
) -> tuple[Path, Path]:
    """Write Markdown + CSV for partner sharing."""
    meta, rows = load_compare_summary(summary_path)
    manifest = _load_manifest_for_summary(summary_path)
    out_dir.mkdir(parents=True, exist_ok=True)

    stem = summary_path.stem.replace("_summary", "")
    md_path = out_dir / f"{stem}_table.md"
    csv_path = out_dir / f"{stem}_table.csv"

    finished = meta.get("finished_at")
    finished_s = (
        datetime.fromtimestamp(finished, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        if finished
        else "n/a"
    )
    duration_min = manifest.get("duration_minutes") if manifest else None
    latencies = manifest.get("latencies_sec") if manifest else [r.get("latency_sec") for r in rows]
    poll = manifest.get("poll_seconds") if manifest else "n/a"
    run_title = title or f"Polymarket paper bot — latency comparison ({stem})"

    headers = [
        "Simulated delay (s)",
        "Realized PnL (USD)",
        "Trades (fills)",
        "Signals",
        "Skipped fills",
        "Edge gone (skipped)",
        "Avg pair cost drift",
        "Session ID",
    ]
    headers_ru = [
        "Задержка (сек)",
        "PnL ($)",
        "Сделок",
        "Сигналов",
        "Пропусков",
        "Edge исчез",
        "Сдвиг pair",
        "Сессия",
    ]

    table_rows: list[list[str]] = []
    for r in rows:
        drift = r.get("avg_pair_cost_drift")
        drift_s = f"{drift:+.4f}" if drift is not None else "n/a"
        table_rows.append(
            [
                r.get("latency", f"{r.get('latency_sec', 0):g}s"),
                f"{r.get('pnl', 0):.2f}",
                str(r.get("trades", r.get("fills", 0))),
                str(r.get("signals", "—")),
                str(r.get("skipped", 0)),
                str(r.get("skipped_edge_gone", 0)),
                drift_s,
                r.get("session", ""),
            ]
        )

    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(table_rows)

    def _md_row(cells: list[str]) -> str:
        return "| " + " | ".join(cells) + " |"

    lines = [
        f"# {run_title}",
        "",
        "| | |",
        "|---|---|",
        f"| **Run finished** | {finished_s} |",
        (
            f"| **Duration per variant** | {duration_min:g} min ({duration_min / 60:g} h) |"
            if duration_min is not None
            else "| **Duration per variant** | n/a |"
        ),
        f"| **Delays tested (s)** | {', '.join(str(x) for x in latencies)} |",
        f"| **Poll interval** | {poll} s |",
        f"| **Mode** | Paper (simulated execution delay + CLOB re-quote) |",
        f"| **Source** | `{summary_path.name}` |",
        "",
        "## Results",
        "",
        _md_row(headers),
        _md_row(["---"] * len(headers)),
    ]
    for row in table_rows:
        lines.append(_md_row(row))

    lines.extend(
        [
            "",
            "## Column guide (EN)",
            "",
            "- **Simulated delay** — wait time after signal before order (seconds).",
            "- **Realized PnL** — sum of closed positions only (paper, not live).",
            "- **Trades** — positions actually opened after delay check.",
            "- **Skipped / Edge gone** — signal lost because pair price moved before fill.",
            "- **Avg pair cost drift** — how much UP+DOWN buy sum increased during delay (+ = worse for arb).",
            "",
            "## Пояснение (RU)",
            "",
            "- Сравнение **7 независимых paper-кошельков** за один запуск.",
            "- Большой разброс PnL за 2 ч — мало данных; выбросы часто из `cheap_side` / `late_bond` в paper.",
            "- **Вывод для партнёров:** чем больше задержка, тем чаще edge пропадает; 0 s — лучший ориентир среди вариантов.",
            "",
            f"*Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}*",
        ]
    )

    md_path.write_text("\n".join(lines), encoding="utf-8")
    return md_path, csv_path


def export_latest_by_prefix(prefix: str, log_dir: Path, reports_dir: Path) -> tuple[Path, Path, Path]:
    summary = _find_summary(prefix, log_dir)
    if not summary:
        raise FileNotFoundError(f"No summary found for prefix '{prefix}' in {log_dir}")
    md, csv = export_compare_table(summary, reports_dir)
    return summary, md, csv
