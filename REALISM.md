# Реалистичный paper-тест (и путь к live)

## Что уже можно включить сейчас

В `.env`:

```bash
BOT_REALISM=true
```

Это автоматически включает:

| Параметр | Значение | Зачем |
|----------|----------|--------|
| `BOT_USE_POLY_FEES` | on | Комиссия taker как на Polymarket: `fee = C × 0.07 × p × (1-p)` для crypto |
| `BOT_RESOLUTION` | `polymarket` | Исход рынка из Gamma `outcomePrices`, не Binance |
| `BOT_STRATEGIES` | `pair_arb` | Только арбитраж пары (без «лотереи» cheap_side / late_bond) |
| `BOT_MAX_SIZE_USDC` | 30 | Ограничение размера позиции |
| `BOT_MIN_ORDER_USDC` | 5 | Минимальный ордер как на CLOB |

Задержки те же:

```bash
nohup .venv/bin/python main.py run \
  --compare-latency 0,0.2,0.5,1,1.5,2,3 \
  --hours 6 \
  --session realistic6h \
  --log-dir data/logs \
  -v > data/logs/realistic6h_master.txt 2>&1 &
```

---

## Про «плюс на всех задержках»

С **реальными** комиссиями и задержкой это **не** следует из теории.

- Каждая секунда задержки → цена pair чаще уходит → **Edge gone**.
- Комиссия crypto пик ~**1.75%** эффективно около 50¢ (на $50 notional) — съедает тонкий edge 0.8–2%.
- **Плюс на 0s, 0.2s, 1s, 3s одновременно** в live почти нереалистичен; ожидайте лучший результат у **0–0.5s** и хуже при 1–3s.

---

## Paper vs «как с реальными деньгами и IP»

| Уровень | Что делает | Статус |
|---------|------------|--------|
| **A. Realism paper** | Poly fees + Gamma resolution + min order + задержки | ✅ `BOT_REALISM=true` |
| **B. Live micro** | Реальный кошелёк, $5–20 на сделку, CLOB taker | ❌ нужен код + ключи |
| **C. Production** | VPS рядом с API, WebSocket, тот же IP всегда | ❌ инфраструктура |

### B. Live (следующий шаг в коде)

1. Кошелёк Polygon + USDC.
2. API keys Polymarket CLOB (`POLYMARKET_API_KEY`, secret, passphrase).
3. `BOT_MODE=live` — размещение **market/taker** ордеров через официальный SDK.
4. Начать с **$5** (`minimum_order_size`) на **pair_arb** только.

### C. Инфраструктура (без этого IP «как дома» не будет)

1. **VPS** (EU/US, низкий ping до `clob.polymarket.com`) — один сервер = один стабильный IP.
2. Не гонять 7 потоков compare в live — только **один** бот с одной задержкой.
3. **WebSocket** CLOB вместо poll 3–5s (сейчас главный разрыв с HFT).
4. Опционально: прокси только если Polymarket ограничивает регион (не для «прибыли»).

---

## Рекомендуемый порядок действий

1. **Сейчас:** прогон 6h с `BOT_REALISM=true` и теми же задержками → сравнить таблицу с прошлым `my2h`.
2. Если **0s** не в плюсе при realism — live тоже вряд ли будет; крутить `BOT_MIN_PAIR_EDGE` (0.012–0.02).
3. Если paper 0s стабильно + — планировать **live micro** ($100–300 банк).
4. Перенос на **VPS** + WebSocket — отдельная задача в коде.

---

## Переменные .env (полный список realism)

```bash
BOT_REALISM=true
BOT_USE_POLY_FEES=true
BOT_RESOLUTION=polymarket
BOT_STRATEGIES=pair_arb
BOT_MIN_PAIR_EDGE=0.012
BOT_MIN_ORDER_USDC=5
BOT_MAX_SIZE_USDC=30
BOT_SLIPPAGE_BPS=15
BOT_SKIP_IF_EDGE_GONE=true
```

Документация комиссий: https://docs.polymarket.com/trading/fees
