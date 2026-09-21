# Sniper Forex Bot V1 Foundation

This is the first safe development foundation for a Python Forex trading bot.

The project is intentionally set to DEMO/SAFE mode. It connects to MetaTrader 5,
reads market data, calculates indicators, checks basic candlestick patterns, and
prints results. It does not place live trades.

## Markets

- EURUSD
- GBPUSD
- USDJPY
- XAUUSD

## Trading Styles

- Scalping
- Day trading
- Swing trading

## Strategy Areas

- Technical analysis
- Candlestick patterns
- Smart Money Concepts placeholders
- PO3 + inverse Fair Value Gap strategy
- Risk management
- Backtesting foundation

## Modes

Choose the bot mode in `config/settings.py`:

```python
BACKTEST_ENABLED = True
PAPER_TRADING_ENABLED = True
LIVE_TRADING_ENABLED = False
```

When `BACKTEST_ENABLED` is `True`, the bot runs historical simulation and saves:

- `backtests/backtest_results.csv`
- `backtests/backtest_trades.csv`
- `backtests/accepted_signals.csv`
- `backtests/rejected_signals.csv`

When `BACKTEST_ENABLED` is `False`, the bot runs the normal market scanner. If
`PAPER_TRADING_ENABLED` is also `True`, it can create simulated paper trades
only. `LIVE_TRADING_ENABLED` should remain `False` for V1.

Backtest debugging uses `BACKTEST_MIN_TRADE_SCORE`, so historical tests can be
looser while live/paper trade filtering still uses `MIN_TRADE_SCORE`.

## PO3 + iFVG Strategy

The PO3+iFVG module lives in `strategies/po3_ifvg_strategy.py`. It looks for:

- Accumulation range
- Liquidity manipulation sweep
- Strong displacement
- Inverse FVG flip
- iFVG retest and entry confirmation

The live scanner uses separate timeframes for the complete scalping model:

```python
PO3_BIAS_TIMEFRAME = "M15"
PO3_STRUCTURE_TIMEFRAME = "M5"
PO3_ENTRY_TIMEFRAME = "M1"
```

- `M15` bias keeps trades aligned with the larger move.
- `M5` structure detects accumulation, manipulation, displacement, and iFVG.
- `M1` entry candles confirm the final iFVG retest/refinement.

Tune it in `config/settings.py` with values such as:

```python
PO3_ACCUMULATION_LOOKBACK = 20
PO3_SWEEP_LOOKBACK = 20
PO3_MIN_RISK_REWARD_RATIO = 2.0
PO3_MAX_SPREAD_POINTS = 25
PO3_MAX_TRADES_PER_PAIR_PER_SESSION = 1
```

The strategy can accept higher-timeframe bias with `directional_bias="BUY"` or
`directional_bias="SELL"`. Use M5 candles for structure and optionally pass M1
candles as `entry_candles` for entry refinement.

## Running V1 Modes

Set the mode with `.env` values read by `config/settings.py`:

```text
BOT_MODE = "SCANNER"
```

Available modes:

- `SCANNER`: scan markets and print PO3+iFVG signals only.
- `BACKTEST`: run the PO3+iFVG backtest only.
- `PAPER`: scan markets and create simulated paper trades only.
- `DEMO_AUTO`: safety-gated demo automation mode. V1 can send MT5 demo orders only when a strict PO3+iFVG signal appears and the connected account is demo.
- `REAL_AUTO`: safety-gated real automation mode. It can send MT5 live orders only when the connected account is real, live trading is enabled, auto trading is enabled, and the exact real-risk confirmation is present.

Demo execution reads the broker's symbol filling mode. If MT5 returns retcode
`10030`, the executor retries once with a different IOC/FOK/RETURN mode and
records both attempts in `logs/trade_execution_log.csv`.

Every demo execution decision is also written to:

- `logs/demo_execution_decision_log.csv`

The decision log uses explicit statuses for the important execution path:

- `SENT_TO_EXECUTOR`
- `ORDER_SEND_SUCCESS`
- `ORDER_SEND_FAILED`
- `BLOCKED_MISSING_ENTRY_SL_TP`
- `BLOCKED_INSIDE_ACCUMULATION`
- `BLOCKED_RR_INVALID`
- `BLOCKED_AUTO_TRADING_DISABLED`
- `BLOCKED_NOT_DEMO_ACCOUNT`
- `BLOCKED_INSUFFICIENT_MARGIN`
- `ORDER_SEND_FAILED_NO_MONEY`

V1 uses fixed safe lot sizing by default:

```python
FORCE_FIXED_LOT_SIZE = True
FIXED_LOT_SIZE = 0.01
MIN_LOT_SIZE = 0.01
MAX_LOT_SIZE = 0.02
MAX_LOT_SIZE_BY_SYMBOL = {
    "EURUSD": 0.01,
    "GBPUSD": 0.01,
    "USDJPY": 0.01,
    "XAUUSD": 0.01,
}
```

The executor checks required margin before `order_send()`. If MT5 returns
retcode `10019` (`TRADE_RETCODE_NO_MONEY`), the bot logs
`ORDER_SEND_FAILED_NO_MONEY` and does not retry the same volume.

Run any selected mode with:

```powershell
.\venv\Scripts\python.exe .\main.py
```

Git Bash:

```bash
source venv/Scripts/activate
python main.py
```

V1 writes logs to:

- `logs/bot_run_log.csv`
- `logs/signal_log.csv`
- `logs/trade_execution_log.csv`
- `logs/safety_block_log.csv`
- `logs/heartbeat_log.csv`

## Telegram Alerts

Telegram alerts can notify you when an MT5 demo order is triggered.

Add these values to `.env`:

```env
TELEGRAM_NOTIFICATIONS_ENABLED=True
TELEGRAM_BOT_TOKEN=your_bot_token_here
TELEGRAM_CHAT_ID=your_chat_id_here
```

To find your chat ID:

1. Open Telegram and send any message to your bot.
2. Run:

```powershell
.\venv\Scripts\python.exe scripts\get_telegram_chat_id.py
```

Test Telegram from the project root with:

```powershell
.\venv\Scripts\python.exe .\notifications\test_telegram.py
```

The bot sends Telegram alerts only for trade-related events: valid signal sent
to executor, order success, order failure, blocked valid signal, or bot error.
It does not send alerts for every `NO_TRADE` heartbeat.

Trade alerts use this format:

```text
🚨 SNIPER BOT TRADE SIGNAL

Symbol/Pair: {symbol}
Direction: {BUY/SELL}
Entry: {entry}
SL: {stop_loss}
TP: {take_profit}
TP1: {tp1 if available}
TP2: {tp2 if available}
Lot Size: {volume}
Risk-to-Reward: {risk_to_reward}
Strategy: PO3+iFVG
Mode: {BOT_MODE}
Status: {status}
Reason: {reason}
```

## PO3 Near-Miss Diagnostics

PO3 diagnostics explain why strict setups do not trigger. Configure them in
`config/settings.py`:

```python
PO3_DIAGNOSTICS_ENABLED = True
PO3_PRINT_CLOSEST_SETUP = True
PO3_OBSERVATION_MODE = True
PO3_SESSION_TIMEZONE = "UTC"
PO3_IFVG_FLIP_REQUIRE_CLOSE = True
PO3_IFVG_FLIP_LOOKBACK_CANDLES = 30
PO3_IFVG_RETEST_TOLERANCE_ATR = 0.15
PO3_ACCUMULATION_MIN_CANDLES = 8
PO3_ACCUMULATION_MAX_CANDLES = 50
PO3_MAX_RANGE_ATR_MULTIPLIER = 4.0
PO3_ALLOW_SYMBOL_SPECIFIC_ACCUMULATION = True
PO3_XAUUSD_MAX_RANGE_ATR_MULTIPLIER = 5.0
```

Each scan writes one row per symbol to:

- `logs/po3_ifvg_diagnostics.csv`
- `logs/po3_daily_summary.csv`

The console prints the closest setup and its missing requirements. Observation
mode never converts a near miss into `BUY` or `SELL`, and the trade executor
explicitly blocks signals marked `observation_only`.

The iFVG detector requires an invalidating close after the sweep. Gold may use
a wider accumulation range because its volatility differs from major FX pairs;
all other PO3, session, spread, retest, and minimum 1:2 RR requirements remain
mandatory.

## Continuous Runner

Forex Bot V1 can continuously monitor the market instead of scanning once.
Configure it in `config/settings.py`:

```python
RUN_CONTINUOUSLY = True
SCAN_INTERVAL_SECONDS = 30
RUN_ONLY_ON_NEW_CANDLE = True
MAX_RUNTIME_MINUTES = 0
HEARTBEAT_LOG_ENABLED = True
```

When `RUN_CONTINUOUSLY = True`, these modes loop until stopped with `Ctrl+C`:

- `BOT_MODE = "SCANNER"`: repeatedly scan and print signals only.
- `BOT_MODE = "PAPER"`: repeatedly scan and simulate paper trades only.
- `BOT_MODE = "DEMO_AUTO"`: repeatedly scan and send demo orders only if strict PO3+iFVG and safety checks pass.
- `BOT_MODE = "REAL_AUTO"`: repeatedly scan and send live MT5 orders only if strict PO3+iFVG and all real-account safety checks pass.

`BOT_MODE = "BACKTEST"` still runs as a one-shot historical simulation.

Run:

```bash
source venv/Scripts/activate
python main.py
```

Real trading is supported but blocked by default. To arm it, put these values in `.env`:

```text
BOT_MODE=REAL_AUTO
ACCOUNT_MODE=REAL
AUTO_TRADING_ENABLED=True
LIVE_TRADING_ENABLED=True
DEMO_AUTO_TRADING_ENABLED=False
REAL_ACCOUNT_CONFIRMATION=I_ACCEPT_REAL_TRADING_RISK
```

Start with `FIXED_LOT_SIZE = 0.01`, one symbol, and active human monitoring.

## Setup

Use the Python 3.12 virtual environment created in this project:

```bash
source venv/Scripts/activate
python -m pip install -r requirements.txt
python main.py
```

If you are using PowerShell instead of Git Bash:

```powershell
.\venv\Scripts\Activate.ps1
python main.py
```

## Safety Notice

V1 is demo-only. Demo-auto order placement is allowed only for MT5 demo
accounts. Real-account trading remains blocked by default.

Final V1 safety defaults live in `config/settings.py`:

```python
DEMO_SAFE_MODE = True
DEMO_AUTO_TRADING_ENABLED = True
LIVE_TRADING_ENABLED = False
REAL_ACCOUNT_CONFIRMATION = ""
```

The safety layer in `execution/safety_layer.py` blocks real-account trading by
default. If live trading is ever added later, `LIVE_TRADING_ENABLED` must be
explicitly enabled and `REAL_ACCOUNT_CONFIRMATION` must equal:

```text
I_ACCEPT_REAL_TRADING_RISK
```

Do not enable live trading for V1.

## Tests

Run the local unit tests with:

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests
```
