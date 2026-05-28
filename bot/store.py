from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any


class Store:
    def __init__(self, db_path: Path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                kind TEXT NOT NULL,
                slug TEXT NOT NULL,
                outcome TEXT,
                price REAL,
                edge REAL,
                size_usdc REAL,
                reason TEXT
            );
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                slug TEXT NOT NULL,
                outcome TEXT NOT NULL,
                side TEXT NOT NULL,
                price REAL NOT NULL,
                size_usdc REAL NOT NULL,
                shares REAL NOT NULL,
                fee REAL NOT NULL,
                kind TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS resolutions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                slug TEXT NOT NULL,
                winning_outcome TEXT NOT NULL,
                pnl REAL NOT NULL,
                detail TEXT
            );
            CREATE TABLE IF NOT EXISTS snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                cash REAL NOT NULL,
                equity REAL NOT NULL,
                open_positions INTEGER NOT NULL,
                meta TEXT
            );
            CREATE TABLE IF NOT EXISTS fill_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                kind TEXT NOT NULL,
                slug TEXT NOT NULL,
                latency_sec REAL NOT NULL,
                pair_cost_signal REAL,
                pair_cost_fill REAL,
                edge_signal REAL,
                edge_fill REAL,
                up_buy_signal REAL,
                down_buy_signal REAL,
                filled INTEGER NOT NULL,
                skip_reason TEXT
            );
            """
        )
        self.conn.commit()

    def log_fill_attempt(self, row: dict[str, Any]) -> None:
        self.conn.execute(
            """INSERT INTO fill_attempts (
                ts, kind, slug, latency_sec, pair_cost_signal, pair_cost_fill,
                edge_signal, edge_fill, up_buy_signal, down_buy_signal, filled, skip_reason
            ) VALUES (
                :ts, :kind, :slug, :latency_sec, :pair_cost_signal, :pair_cost_fill,
                :edge_signal, :edge_fill, :up_buy_signal, :down_buy_signal, :filled, :skip_reason
            )""",
            {**row, "ts": time.time()},
        )
        self.conn.commit()

    def latency_stats(self) -> dict[str, Any]:
        cur = self.conn.cursor()
        try:
            total = cur.execute("SELECT COUNT(*) FROM fill_attempts").fetchone()[0]
        except sqlite3.OperationalError:
            return {}
        if total == 0:
            return {}
        filled = cur.execute("SELECT COUNT(*) FROM fill_attempts WHERE filled=1").fetchone()[0]
        skipped = total - filled
        row = cur.execute(
            """
            SELECT
              AVG(pair_cost_fill - pair_cost_signal) AS avg_pair_drift,
              AVG(edge_fill - edge_signal) AS avg_edge_drift,
              AVG(latency_sec) AS avg_latency
            FROM fill_attempts
            WHERE pair_cost_signal IS NOT NULL AND pair_cost_fill IS NOT NULL
            """
        ).fetchone()
        edge_gone = cur.execute(
            "SELECT COUNT(*) FROM fill_attempts WHERE skip_reason LIKE 'edge_gone%'"
        ).fetchone()[0]
        return {
            "fill_attempts": total,
            "filled": filled,
            "skipped": skipped,
            "skipped_edge_gone": edge_gone,
            "avg_pair_cost_drift": row[0],
            "avg_edge_drift": row[1],
            "avg_latency_sec": row[2],
        }

    def log_signal(self, row: dict[str, Any]) -> None:
        self.conn.execute(
            """INSERT INTO signals (ts, kind, slug, outcome, price, edge, size_usdc, reason)
               VALUES (:ts, :kind, :slug, :outcome, :price, :edge, :size_usdc, :reason)""",
            {**row, "ts": time.time()},
        )
        self.conn.commit()

    def log_trade(self, row: dict[str, Any]) -> None:
        self.conn.execute(
            """INSERT INTO trades (ts, slug, outcome, side, price, size_usdc, shares, fee, kind)
               VALUES (:ts, :slug, :outcome, :side, :price, :size_usdc, :shares, :fee, :kind)""",
            {**row, "ts": time.time()},
        )
        self.conn.commit()

    def log_resolution(self, slug: str, winning: str, pnl: float, detail: dict) -> None:
        self.conn.execute(
            """INSERT INTO resolutions (ts, slug, winning_outcome, pnl, detail)
               VALUES (?, ?, ?, ?, ?)""",
            (time.time(), slug, winning, pnl, json.dumps(detail)),
        )
        self.conn.commit()

    def log_snapshot(self, cash: float, equity: float, open_positions: int, meta: dict) -> None:
        self.conn.execute(
            """INSERT INTO snapshots (ts, cash, equity, open_positions, meta)
               VALUES (?, ?, ?, ?, ?)""",
            (time.time(), cash, equity, open_positions, json.dumps(meta)),
        )
        self.conn.commit()

    def summary(self) -> dict[str, Any]:
        cur = self.conn.cursor()
        trades = cur.execute("SELECT COUNT(*) c, COALESCE(SUM(size_usdc),0) v FROM trades").fetchone()
        res = cur.execute("SELECT COALESCE(SUM(pnl),0) p, COUNT(*) c FROM resolutions").fetchone()
        sig = cur.execute("SELECT COUNT(*) c FROM signals").fetchone()
        last = cur.execute("SELECT * FROM snapshots ORDER BY id DESC LIMIT 1").fetchone()
        out = {
            "signals": sig["c"],
            "trades": trades["c"],
            "volume_usdc": trades["v"],
            "resolved_pnl": res["p"],
            "resolutions": res["c"],
            "last_snapshot": dict(last) if last else None,
        }
        out.update(self.latency_stats())
        return out
