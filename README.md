# Polymarket Crypto Paper Bot

Paper-trading bot that replicates the **core mechanics** of high-volume BTC/ETH Up-Down wallets (including `0xe1d6b51521...907c`).

This is **not** a guaranteed-money "bug exploit". The edge is structural:

1. **Pair arb** — sometimes `UP_buy + DOWN_buy < $1`. Buying both locks ~$1 payout at resolution.
2. **Cheap side** — spot moved since window open, but one outcome is still priced 5–35¢.
3. **Late bond** — near window end, buy the side aligned with spot at 80–97¢.

The whale made ~$797k when competition and fees were lower. **May 2026: that wallet is mostly inactive** (~$15k/month). Expect paper results ≠ their peak.

## Quick start (1 week test)

```bash
cd /Users/mac/work/polymarket
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

# Smoke test (one scan)
python main.py run --once

# Run 5 minutes (good for catching signals)
python main.py run --minutes 5

# Run for a week (background)
nohup python main.py run -v > data/bot.log 2>&1 &

# Check progress anytime
python main.py report
```

## Architecture

```
main.py          CLI (run / report)
bot/engine.py    poll loop: discover markets → quote → signals → paper fills → resolve
bot/markets.py   Gamma API: find btc-updown-5m-{timestamp} slugs
bot/clob.py      CLOB /price: UP and DOWN buy prices
bot/spot.py      Binance BTC/ETH (Chainlink proxy for paper resolution)
bot/strategy.py  pair_arb | cheap_side | late_bond
bot/paper.py     simulated wallet + resolution
bot/store.py     SQLite: signals, trades, PnL
```

## Configuration (.env)

| Variable | Default | Meaning |
|----------|---------|---------|
| `BOT_MODE` | `paper` | Only `paper` implemented |
| `BOT_ASSETS` | `btc,eth` | Coins to scan |
| `BOT_INTERVALS` | `5m,15m` | Window sizes |
| `BOT_POLL_SECONDS` | `5` | Scan frequency |
| `BOT_MIN_PAIR_EDGE` | `0.008` | Min edge after fees to trade pair |
| `BOT_STARTING_USDC` | `1000` | Paper bankroll |

## Execution latency (paper)

Simulates **average order processing delay**: sleep → re-fetch CLOB prices → optional skip if edge disappeared → slippage on fill.

| CLI | Example |
|-----|---------|
| `--latency SEC` | Single run with delay: `python main.py run --latency 0.5 --minutes 30` |
| `--compare-latency "0,0.3,0.5,1,2"` | **Any number** of parallel paper wallets; table + JSON summary |
| `--log-dir data/logs` | Per-session `.log` files + `manifest.json` + `summary.json` |
| `.env` | `BOT_EXECUTION_LATENCY_SEC`, `BOT_SLIPPAGE_BPS` (default 10), `BOT_SKIP_IF_EDGE_GONE` |

```bash
# 6h compare, 5 delays — logs + SQLite per variant
./run_compare.sh 6h "0,0.3,0.5,1,2" compare6h

# Or manually (any count of delays)
.venv/bin/python main.py run --compare-latency 0,0.3,0.5,1,2,3 --hours 6 --session compare6h --log-dir data/logs -v

# Single 6h run with auto log file
.venv/bin/python main.py run --hours 6 --session solo6h -v
```

**Where logs go**

| File | Content |
|------|---------|
| `data/logs/{session}_{stamp}_lat0s.log` | One file per latency variant (compare mode) |
| `data/logs/{session}_{stamp}_manifest.json` | Run config: latencies, DB paths, log paths |
| `data/logs/{session}_{stamp}_summary.json` | Final comparison table (JSON) |
| `data/paper_bot_{session}_lat*.db` | SQLite: signals, trades, fill_attempts, snapshots |
| `nohup ... > data/logs/*_master.txt` | Console copy when using `run_compare.sh` |

Log lines: `SIGNAL`, `FILL`, `SKIP`, `PROGRESS` (every 10 ticks), `tick #N`. Report: `python main.py report --session compare6h_lat1s`.

### Задержка (RU)

- **Задержка** = среднее время от сигнала до исполнения (сеть + API + очередь).
- **`--compare-latency 0,0.3,0.5,1,2`** — сколько угодно вариантов через запятую; у каждого свой лог и своя БД.
- Чем больше задержка, тем чаще `edge_gone` и дороже pair → меньше PnL в paper.

## Going live (later)

Live mode needs Polymarket CLOB credentials, USDC on Polygon, and fee-aware execution. **Do not go live until paper mode is profitable for several days.** Slippage and taker fees often kill the edge.

## Honest expectations

- ~55% of 5m crypto flow is bots; you compete on **latency**.
- Copy-trading these wallets fails (Polymarket [COPYCAT](https://news.polymarket.com/p/copycat) article).
- Resolution uses **Chainlink BTC/USD**; paper bot uses Binance as approximation.
