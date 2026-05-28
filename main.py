#!/usr/bin/env python3
from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

from bot.config import DATA_DIR, Settings
from bot.engine import BotEngine
from bot.logging_setup import (
    append_compare_summary,
    attach_file_log,
    setup_console_logging,
    write_run_manifest,
)
from bot.export_compare import export_compare_table, export_latest_by_prefix
from bot.store import Store

REPORTS_DIR = DATA_DIR / "reports"


def db_path(session: str | None) -> Path:
    if not session:
        return DATA_DIR / "paper_bot.db"
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in session)
    return DATA_DIR / f"paper_bot_{safe}.db"


def _format_duration(minutes: float) -> str:
    if minutes >= 60 and abs(minutes % 60) < 0.01:
        h = minutes / 60
        return f"{h:g} ч ({minutes:g} мин)"
    return f"{minutes:g} мин"


def _log_dir_from_args(args: argparse.Namespace) -> Path:
    raw = getattr(args, "log_dir", None)
    return Path(raw) if raw else DATA_DIR / "logs"


def _run_stamp() -> str:
    return time.strftime("%Y%m%d_%H%M%S")


def _print_session_summary(session: dict, summary: dict, label: str, args: argparse.Namespace) -> None:
    snap = summary.get("last_snapshot") or {}
    print()
    print(f"=== {label} ===")
    print(f"  Проходов (тиков):     {session.get('ticks', 1)}")
    print(f"  Сигналов за сессию:   {session.get('signals', 0)}")
    print(f"  Сделок за сессию:     {session.get('trades', 0)}")
    print(f"  Кэш (paper):          ${snap.get('cash', 0):.2f}")
    print(f"  Открытых позиций:     {snap.get('open_positions', 0)}")
    print(f"  Реализованный PnL:    ${summary.get('resolved_pnl', 0):.2f}")
    print(f"  Всего сделок в БД:    {summary.get('trades', 0)}")
    if summary.get("fill_attempts"):
        print(f"  --- Задержка исполнения ---")
        print(f"  Попыток входа:        {summary.get('fill_attempts', 0)}")
        print(f"  Исполнено:            {summary.get('filled', 0)}")
        print(f"  Пропущено (latency):  {summary.get('skipped', 0)}")
        print(f"  Edge исчез (gone):    {summary.get('skipped_edge_gone', 0)}")
        drift = summary.get("avg_pair_cost_drift")
        if drift is not None:
            print(f"  Сдвиг pair_cost:      {drift:+.4f} (после задержки)")
        edrift = summary.get("avg_edge_drift")
        if edrift is not None:
            print(f"  Сдвиг edge:           {edrift:+.4f}")
    if session.get("trades", 0) == 0:
        print("  → За сессию edge не поймали. Попробуй --minutes 15 или BOT_POLL_SECONDS=3")
    sid = getattr(args, "session", None)
    report_hint = f"python main.py report --session {sid}" if sid else "python main.py report"
    print(f"  Подробнее: {report_hint}")
    print()


def _session_name_for_latency(lat: float, base: str | None) -> str:
    tag = f"lat{lat:g}s".replace(".", "_")
    return f"{base}_{tag}" if base else tag


def _run_one_session(
    settings: Settings,
    minutes: float | None,
    once: bool,
    session: str | None,
    label: str,
    stop: dict,
) -> tuple[dict, dict]:
    db = db_path(session)
    store = Store(db)
    engine = BotEngine(settings, store)
    engine._label = label

    def _stop_engine(*_):
        stop["flag"] = True
        engine.stop()

    if once:
        stats = engine.tick()
        return {"ticks": 1, "signals": stats["signals"], "trades": stats["trades"], **stats}, store.summary()

    if minutes:
        session_stats = engine.run_for_minutes(minutes, should_stop=lambda: stop["flag"])
        return session_stats, store.summary()
    engine.run_forever(should_stop=lambda: stop["flag"])
    return {}, store.summary()


def _print_compare_table(rows: list[dict], n: int) -> None:
    print("\n" + "=" * 72)
    print(f"СРАВНЕНИЕ ЗАДЕРЖЕК ({n} paper-кошельков, один запуск)")
    print("=" * 72)
    print(f"{'Задержка':>10} | {'PnL':>10} | {'Сделок':>7} | {'Skip':>6} | {'Edge gone':>9} | {'Δ pair':>8}")
    print("-" * 72)
    for r in rows:
        drift = r.get("avg_pair_cost_drift")
        drift_s = f"{drift:+.4f}" if drift is not None else "n/a"
        print(
            f"{r['latency']:>10} | ${r['pnl']:>9.2f} | {r['trades']:>7} | "
            f"{r.get('skipped', 0):>6} | {r.get('skipped_edge_gone', 0):>9} | {drift_s:>8}"
        )
    print("=" * 72 + "\n")


def cmd_run(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    if settings.mode != "paper":
        logging.error("Only paper mode is implemented. Set BOT_MODE=paper in .env")
        return 1

    if getattr(args, "compare_latency", None):
        latencies = [float(x.strip()) for x in args.compare_latency.split(",") if x.strip()]
        if len(latencies) < 1:
            print("Укажи хотя бы одну задержку: --compare-latency 0,0.5,1")
            return 1
        minutes = getattr(args, "minutes", None)
        if getattr(args, "hours", None):
            minutes = args.hours * 60
        if not minutes:
            minutes = 30.0
            print(f"Сравнение задержек: по умолчанию {_format_duration(minutes)} на каждый вариант\n")
        settings.poll_seconds = min(settings.poll_seconds, 3.0)

        log_dir = _log_dir_from_args(args)
        stamp = _run_stamp()
        base_sess = getattr(args, "session", None) or "compare"
        manifest_path = log_dir / f"{base_sess}_{stamp}_manifest.json"
        summary_json = log_dir / f"{base_sess}_{stamp}_summary.json"

        sessions_plan = [
            {
                "latency_sec": lat,
                "session": _session_name_for_latency(lat, base_sess),
                "db": str(db_path(_session_name_for_latency(lat, base_sess))),
                "log_file": str(
                    log_dir / f"{base_sess}_{stamp}_lat{str(lat).replace('.', '_')}s.log"
                ),
            }
            for lat in latencies
        ]
        write_run_manifest(
            manifest_path,
            {
                "mode": "compare-latency",
                "latencies_sec": latencies,
                "duration_minutes": minutes,
                "poll_seconds": settings.poll_seconds,
                "sessions": sessions_plan,
            },
        )

        compare_rows: list[dict] = []
        lock = threading.Lock()
        threads: list[threading.Thread] = []
        verbose = getattr(args, "verbose", False)

        def worker(lat: float, log_path: Path, sess: str) -> None:
            attach_file_log(log_path, verbose=verbose, thread_only=True)
            s = replace(settings, execution_latency_sec=lat)
            local_stop = {"flag": False}
            logging.getLogger("bot.engine").info(
                "=== старт варианта latency=%.4fs session=%s db=%s ===",
                lat,
                sess,
                db_path(sess).name,
            )
            session_stats, summary = _run_one_session(
                s, minutes, False, sess, f"latency={lat}s", local_stop
            )
            row = {
                "latency": f"{lat:g}s",
                "latency_sec": lat,
                "pnl": summary.get("resolved_pnl", 0),
                "trades": session_stats.get("trades", 0),
                "fills": session_stats.get("fills", 0),
                "ticks": session_stats.get("ticks", 0),
                "signals": session_stats.get("signals", 0),
                "skipped": summary.get("skipped", 0),
                "skipped_edge_gone": summary.get("skipped_edge_gone", 0),
                "avg_pair_cost_drift": summary.get("avg_pair_cost_drift"),
                "session": sess,
                "log_file": str(log_path),
                "db": str(db_path(sess)),
            }
            with lock:
                compare_rows.append(row)

        dur_label = _format_duration(minutes)
        print(
            f"Параллельно {len(latencies)} прогонов | задержки (сек): {latencies}\n"
            f"Длительность каждого: {dur_label}\n"
            f"Манифест: {manifest_path}\n"
            f"Логи по вариантам: {log_dir}/{base_sess}_{stamp}_lat*.log\n"
        )
        for item in sessions_plan:
            lat = item["latency_sec"]
            t = threading.Thread(
                target=worker,
                args=(lat, Path(item["log_file"]), item["session"]),
                name=f"lat-{lat:g}",
            )
            threads.append(t)
            t.start()
        for t in threads:
            t.join()

        compare_rows.sort(key=lambda r: r["latency_sec"])
        _print_compare_table(compare_rows, len(compare_rows))
        append_compare_summary(summary_json, compare_rows)
        md_path, csv_path = export_compare_table(summary_json, REPORTS_DIR)
        print(f"Итог JSON: {summary_json}")
        print(f"Таблица для партнёров (MD):  {md_path}")
        print(f"Таблица для партнёров (CSV): {csv_path}")
        print("Отчёты по SQLite:")
        for r in compare_rows:
            print(f"  .venv/bin/python main.py report --session {r['session']}")
        print("Логи:")
        for r in compare_rows:
            print(f"  {r['log_file']}")
        return 0

    if getattr(args, "latency", None) is not None:
        settings.execution_latency_sec = float(args.latency)

    minutes = getattr(args, "minutes", None)
    if getattr(args, "hours", None):
        minutes = args.hours * 60
    if minutes:
        settings.poll_seconds = min(settings.poll_seconds, 3.0)

    sess = getattr(args, "session", None)
    if getattr(args, "latency", None) is not None and not sess:
        sess = _session_name_for_latency(settings.execution_latency_sec, None)

    log_file = getattr(args, "log_file", None)
    if log_file:
        attach_file_log(Path(log_file), verbose=getattr(args, "verbose", False))
    elif sess or minutes or getattr(args, "hours", None):
        stamp = _run_stamp()
        name = sess or "run"
        auto_log = _log_dir_from_args(args) / f"{name}_{stamp}.log"
        attach_file_log(auto_log, verbose=getattr(args, "verbose", False))
        print(f"Лог-файл: {auto_log}\n")

    if sess:
        print(
            f"Сессия: {sess} → {db_path(sess).name} | "
            f"задержка={settings.execution_latency_sec}s slippage={settings.slippage_bps}bps\n"
        )

    stop = {"flag": False}
    session_stats, summary = _run_one_session(
        settings,
        minutes,
        args.once,
        sess,
        f"latency={settings.execution_latency_sec}s",
        stop,
    )
    def _stop(*_):
        stop["flag"] = True

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    if args.once:
        _print_session_summary(session_stats, summary, "Результат одного прохода (run --once)", args)
        return 0
    if minutes:
        label = _format_duration(minutes)
        print(
            f"Запуск на {label} | задержка {settings.execution_latency_sec}s | Ctrl+C — стоп.\n"
        )
        _print_session_summary(session_stats, summary, f"Итог сессии ({label})", args)
        return 0
    _print_session_summary(session_stats, summary, "Итог (остановлен вручную)", args)
    return 0


def cmd_export_compare(args: argparse.Namespace) -> int:
    log_dir = _log_dir_from_args(args)
    if getattr(args, "summary", None):
        summary_path = Path(args.summary)
        if not summary_path.exists():
            print(f"Файл не найден: {summary_path}")
            return 1
        md_path, csv_path = export_compare_table(
            summary_path, REPORTS_DIR, title=getattr(args, "title", None)
        )
    else:
        prefix = getattr(args, "prefix", None) or "my2h"
        try:
            summary_path, md_path, csv_path = export_latest_by_prefix(prefix, log_dir, REPORTS_DIR)
        except FileNotFoundError as err:
            print(err)
            return 1
    print(f"Источник: {summary_path}")
    print(f"Markdown: {md_path}")
    print(f"CSV:      {csv_path}")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    db = db_path(getattr(args, "session", None))
    if not db.exists():
        print(f"Нет базы: {db}")
        print("Сначала запусти run с тем же --session")
        return 1
    store = Store(db)
    s = store.summary()
    print(f"=== Paper bot report ({db.name}) ===")
    for k, v in s.items():
        print(f"{k}: {v}")
    conn = store.conn
    print("\nLast 10 trades:")
    for row in conn.execute("SELECT * FROM trades ORDER BY id DESC LIMIT 10"):
        print(dict(row))
    print("\nLast 5 resolutions:")
    for row in conn.execute("SELECT * FROM resolutions ORDER BY id DESC LIMIT 5"):
        print(dict(row))
    try:
        print("\nLast 10 fill attempts (latency):")
        for row in conn.execute(
            "SELECT * FROM fill_attempts ORDER BY id DESC LIMIT 10"
        ):
            print(dict(row))
    except Exception:
        pass
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Polymarket crypto up/down paper bot")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="cmd", required=True)

    run_p = sub.add_parser("run", help="Run paper trading loop")
    run_p.add_argument("-v", "--verbose", action="store_true", help="Verbose logs")
    run_p.add_argument("--once", action="store_true", help="Single tick (smoke test)")
    run_p.add_argument(
        "--minutes",
        type=float,
        metavar="N",
        help="Run for N minutes (e.g. 5). 360 min = 6 hours, not 12!",
    )
    run_p.add_argument(
        "--hours",
        type=float,
        metavar="H",
        help="Run for H hours (e.g. --hours 12). Overrides --minutes if both set.",
    )
    run_p.add_argument(
        "--session",
        type=str,
        metavar="NAME",
        help="Separate DB per run (e.g. 1h, 2h) for parallel consoles",
    )
    run_p.add_argument(
        "--latency",
        type=float,
        metavar="SEC",
        help="Симуляция задержки исполнения в секундах (0 = мгновенно)",
    )
    run_p.add_argument(
        "--compare-latency",
        type=str,
        metavar="SEC,...",
        help="Несколько задержек за один запуск (любое число), напр. 0,0.3,0.5,1,2",
    )
    run_p.add_argument(
        "--log-dir",
        type=str,
        metavar="DIR",
        default="data/logs",
        help="Каталог для лог-файлов (по умолчанию data/logs)",
    )
    run_p.add_argument(
        "--log-file",
        type=str,
        metavar="PATH",
        help="Явный путь к лог-файлу (одиночный run; иначе auto в --log-dir)",
    )
    run_p.set_defaults(func=cmd_run)

    exp_p = sub.add_parser(
        "export-compare",
        help="Export latency comparison table (MD + CSV) for partners",
    )
    exp_p.add_argument(
        "--summary",
        type=str,
        metavar="PATH",
        help="Path to *_summary.json (default: latest for --prefix)",
    )
    exp_p.add_argument(
        "--prefix",
        type=str,
        metavar="NAME",
        default="my2h",
        help="Session prefix, e.g. my2h → latest my2h_*_summary.json",
    )
    exp_p.add_argument("--log-dir", type=str, default="data/logs")
    exp_p.add_argument("--title", type=str, metavar="TEXT", help="Custom report title")
    exp_p.set_defaults(func=cmd_export_compare)

    rep_p = sub.add_parser("report", help="Show DB stats")
    rep_p.add_argument("-v", "--verbose", action="store_true", help="Verbose logs")
    rep_p.add_argument("--session", type=str, metavar="NAME", help="Match --session from run")
    rep_p.set_defaults(func=cmd_report)

    args = parser.parse_args()
    setup_console_logging(getattr(args, "verbose", False))
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
