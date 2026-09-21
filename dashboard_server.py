"""Read-only local monitoring dashboard for the forex bot."""

from __future__ import annotations

import csv
import json
from datetime import datetime, time, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import MetaTrader5 as mt5

from config.settings import (
    ACTIVE_STRATEGY,
    BOT_MODE,
    DEFAULT_TIMEFRAME,
    DEMO_AUTO_TRADING_ENABLED,
    LIVE_TRADING_ENABLED,
    FIXED_LOT_SIZE,
    MAX_LOT_SIZE,
    MAX_LOT_SIZE_BY_SYMBOL,
    MT5_LOGIN,
    MT5_PASSWORD,
    MT5_PATH,
    MT5_SERVER,
    ORDER_DEVIATION,
    RISK_PERCENT_PER_TRADE,
    REAL_ACCOUNT_CONFIRMATION,
    RUN_ONLY_ON_NEW_CANDLE,
    SCAN_INTERVAL_SECONDS,
    SYMBOLS,
)
from execution.safety_layer import get_safety_status

ROOT = Path(__file__).resolve().parent
LOGS = ROOT / "logs"
PAGE = ROOT / "dashboard.html"


def read_csv(name: str, limit: int = 100) -> list[dict[str, str]]:
    path = LOGS / name
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as file:
            return list(csv.DictReader(file))[-limit:]
    except (OSError, csv.Error):
        return []


def number(value: str | None) -> int:
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def timeframe_seconds(value: str) -> int:
    units = {"M": 60, "H": 3600, "D": 86400}
    value = value.upper().strip()
    try:
        return int(value[1:]) * units.get(value[0], 60)
    except (ValueError, IndexError):
        return 300


def account_snapshot() -> dict:
    """Read account totals directly from the configured MT5 terminal."""
    empty = {
        "connected": False,
        "login": "",
        "server": "",
        "account_type": "DISCONNECTED",
        "trade_mode": None,
        "live_trading_allowed": False,
        "real_account_confirmation_ok": False,
        "safety_reason": "MT5 is not connected.",
        "last_error": "",
        "balance": None,
        "equity": None,
        "floating_pnl": None,
        "realized_pnl_today": None,
        "currency": "",
        "open_positions": 0,
        "margin": None,
        "free_margin": None,
        "margin_level": None,
        "leverage": None,
        "closed_trades_today": 0,
        "wins_today": 0,
        "losses_today": 0,
        "win_rate_today": 0,
    }
    init_kwargs = {"timeout": 5000}
    if MT5_PATH:
        init_kwargs["path"] = MT5_PATH

    if not mt5.initialize(**init_kwargs):
        empty["last_error"] = str(mt5.last_error())
        return empty
    try:
        if MT5_LOGIN and MT5_PASSWORD and MT5_SERVER:
            try:
                login = int(MT5_LOGIN)
            except ValueError:
                empty["last_error"] = "MT5_LOGIN must be numeric."
                return empty
            if not mt5.login(login=login, password=MT5_PASSWORD, server=MT5_SERVER, timeout=5000):
                empty["last_error"] = str(mt5.last_error())
                return empty

        info = mt5.account_info()
        if info is None:
            empty["last_error"] = str(mt5.last_error())
            return empty
        safety = get_safety_status(info)
        account_type = "DEMO" if safety["is_demo_account"] else "REAL"
        start = datetime.combine(datetime.now().date(), time.min)
        deals = mt5.history_deals_get(start, datetime.now()) or ()
        closed = [
            deal for deal in deals
            if getattr(deal, "entry", None) in {mt5.DEAL_ENTRY_OUT, mt5.DEAL_ENTRY_OUT_BY}
        ]
        results = [
            float(deal.profit) + float(deal.swap) + float(deal.commission) + float(deal.fee)
            for deal in closed
        ]
        realized = sum(results)
        wins = sum(result > 0 for result in results)
        losses = sum(result < 0 for result in results)
        positions = mt5.positions_get() or ()
        return {
            "connected": True,
            "login": str(getattr(info, "login", "")),
            "server": str(getattr(info, "server", "")),
            "account_type": account_type,
            "trade_mode": getattr(info, "trade_mode", None),
            "live_trading_allowed": bool(safety["live_trading_allowed"]),
            "real_account_confirmation_ok": bool(safety["real_account_confirmation_ok"]),
            "safety_reason": safety["reason"],
            "last_error": "",
            "balance": round(float(info.balance), 2),
            "equity": round(float(info.equity), 2),
            "floating_pnl": round(float(info.profit), 2),
            "realized_pnl_today": round(realized, 2),
            "currency": str(info.currency),
            "open_positions": len(positions),
            "margin": round(float(info.margin), 2),
            "free_margin": round(float(info.margin_free), 2),
            "margin_level": round(float(info.margin_level), 2) if info.margin else 0,
            "leverage": int(info.leverage),
            "closed_trades_today": len(closed),
            "wins_today": wins,
            "losses_today": losses,
            "win_rate_today": round((wins / len(closed) * 100), 1) if closed else 0,
        }
    except Exception as error:
        empty["last_error"] = str(error)
        return empty
    finally:
        mt5.shutdown()


def market_snapshot() -> dict:
    """Read lightweight MT5 symbol and calendar data for dashboard widgets."""
    snapshot = {
        "connected": False,
        "symbols": [],
        "news": [],
        "last_error": "",
    }
    init_kwargs = {"timeout": 5000}
    if MT5_PATH:
        init_kwargs["path"] = MT5_PATH

    if not mt5.initialize(**init_kwargs):
        snapshot["last_error"] = str(mt5.last_error())
        return snapshot
    try:
        if MT5_LOGIN and MT5_PASSWORD and MT5_SERVER:
            try:
                login = int(MT5_LOGIN)
            except ValueError:
                snapshot["last_error"] = "MT5_LOGIN must be numeric."
                return snapshot
            if not mt5.login(login=login, password=MT5_PASSWORD, server=MT5_SERVER, timeout=5000):
                snapshot["last_error"] = str(mt5.last_error())
                return snapshot

        snapshot["connected"] = True
        for symbol in SYMBOLS:
            info = mt5.symbol_info(symbol)
            tick = mt5.symbol_info_tick(symbol)
            if info is None or tick is None:
                snapshot["symbols"].append({
                    "symbol": symbol,
                    "available": False,
                    "reason": "Symbol not available from MT5.",
                })
                continue
            bid = float(getattr(tick, "bid", 0) or 0)
            ask = float(getattr(tick, "ask", 0) or 0)
            point = float(getattr(info, "point", 0) or 0)
            spread_points = round((ask - bid) / point, 1) if point else 0
            snapshot["symbols"].append({
                "symbol": symbol,
                "available": True,
                "bid": bid,
                "ask": ask,
                "spread_points": spread_points,
                "trade_mode": getattr(info, "trade_mode", ""),
                "volume_min": getattr(info, "volume_min", ""),
                "volume_max": getattr(info, "volume_max", ""),
                "volume_step": getattr(info, "volume_step", ""),
                "max_bot_lot": MAX_LOT_SIZE_BY_SYMBOL.get(symbol.upper(), MAX_LOT_SIZE),
            })

        calendar = getattr(mt5, "calendar_value_history", None)
        if callable(calendar):
            start = datetime.combine(datetime.now().date(), time.min)
            values = calendar(start, datetime.now()) or ()
            for item in list(values)[-8:]:
                snapshot["news"].append({
                    "time": str(getattr(item, "time", "")),
                    "currency": str(getattr(item, "currency", "")),
                    "event": str(getattr(item, "event_name", "") or getattr(item, "name", "")),
                    "impact": str(getattr(item, "impact_type", "") or getattr(item, "importance", "")),
                    "actual": str(getattr(item, "actual_value", "")),
                    "forecast": str(getattr(item, "forecast_value", "")),
                })
        return snapshot
    except Exception as error:
        snapshot["last_error"] = str(error)
        return snapshot
    finally:
        mt5.shutdown()


def dashboard_data() -> dict:
    heartbeats = read_csv("heartbeat_log.csv", 80)
    signals = read_csv("signal_log.csv", 30)
    executions = read_csv("demo_execution_decision_log.csv", 30)
    trades = read_csv("trade_execution_log.csv", 30)
    blocks = read_csv("safety_block_log.csv", 30)
    diagnostics = read_csv("po3_ifvg_diagnostics.csv", 100)
    latest = heartbeats[-1] if heartbeats else {}
    latest_time = parse_time(latest.get("timestamp"))
    age = int((datetime.now() - latest_time).total_seconds()) if latest_time else None
    candle_wait = timeframe_seconds(DEFAULT_TIMEFRAME) + (SCAN_INTERVAL_SECONDS * 2)
    stale_after = max(90, SCAN_INTERVAL_SECONDS * 3, candle_wait if RUN_ONLY_ON_NEW_CANDLE else 0)
    status = "online" if age is not None and age <= stale_after else "offline"

    today = datetime.now().date()
    today_heartbeats = [
        row for row in heartbeats if (parse_time(row.get("timestamp")) or datetime.min).date() == today
    ]
    today_signals = [
        row
        for row in signals
        if (parse_time(row.get("timestamp")) or datetime.min).date() == today
        and row.get("direction", "").upper() in {"BUY", "SELL"}
    ]
    today_trades = [
        row
        for row in executions
        if (parse_time(row.get("timestamp")) or datetime.min).date() == today
        and row.get("status", "").upper() in {
            "PLACED",
            "SUCCESS",
            "EXECUTED",
            "ORDER_SEND_SUCCESS",
        }
    ]

    rejection_counts: dict[str, int] = {}
    for row in diagnostics:
        reason = row.get("rejection_reason", "").strip() or "No rejection"
        rejection_counts[reason] = rejection_counts.get(reason, 0) + 1

    latest_by_symbol: dict[str, dict] = {}
    for row in diagnostics:
        latest_by_symbol[row.get("symbol", "")] = row
    symbol_monitor = []
    for symbol in SYMBOLS:
        row = latest_by_symbol.get(symbol, {})
        checks = [
            row.get("accumulation_detected"),
            row.get("sweep_detected"),
            row.get("displacement_confirmed"),
            row.get("ifvg_flip_confirmed"),
            row.get("ifvg_retest_confirmed"),
        ]
        progress = sum(str(value).lower() == "true" for value in checks)
        symbol_monitor.append({
            "symbol": symbol,
            "price": row.get("current_price") or "—",
            "progress": progress,
            "score": row.get("near_miss_score") or "0",
            "state": row.get("rejection_reason") or "Waiting for market data",
            "timestamp": row.get("timestamp") or "",
        })

    utc_hour = datetime.now(timezone.utc).hour
    if 7 <= utc_hour < 12:
        market_session = "London"
    elif 12 <= utc_hour < 16:
        market_session = "London · New York overlap"
    elif 16 <= utc_hour < 21:
        market_session = "New York"
    elif 0 <= utc_hour < 7:
        market_session = "Asia"
    else:
        market_session = "Off-session"

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "status": status,
        "heartbeat_age_seconds": age,
        "stale_after_seconds": stale_after,
        "config": {
            "mode": BOT_MODE,
            "strategy": ACTIVE_STRATEGY,
            "live_trading": LIVE_TRADING_ENABLED,
            "demo_auto": DEMO_AUTO_TRADING_ENABLED,
            "real_confirmation": REAL_ACCOUNT_CONFIRMATION,
            "scan_interval": SCAN_INTERVAL_SECONDS,
            "timeframe": DEFAULT_TIMEFRAME,
            "new_candle_only": RUN_ONLY_ON_NEW_CANDLE,
            "symbols": list(SYMBOLS),
        },
        "account": account_snapshot(),
        "market": {
            "session": market_session,
            "utc_time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
        "mt5_market": market_snapshot(),
        "risk": {
            "risk_percent": RISK_PERCENT_PER_TRADE,
            "fixed_lot": FIXED_LOT_SIZE,
            "max_lot": MAX_LOT_SIZE,
            "order_deviation": ORDER_DEVIATION,
        },
        "symbol_monitor": symbol_monitor,
        "latest": latest,
        "totals": {
            "scans_today": len(today_heartbeats),
            "symbols_scanned_today": sum(number(row.get("symbols_scanned")) for row in today_heartbeats),
            "signals_today": len(today_signals),
            "trades_today": len(today_trades),
            "blocked_today": sum(number(row.get("trades_blocked")) for row in today_heartbeats),
        },
        "heartbeats": heartbeats[-40:],
        "signals": list(reversed(signals[-10:])),
        "executions": list(reversed((executions or trades)[-10:])),
        "blocks": list(reversed(blocks[-10:])),
        "rejections": [
            {"reason": reason, "count": count}
            for reason, count in sorted(rejection_counts.items(), key=lambda item: item[1], reverse=True)[:5]
        ],
    }


class DashboardHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/status":
            payload = json.dumps(dashboard_data(), default=str).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if path in {"/", "/index.html"}:
            payload = PAGE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        self.send_error(404)

    def log_message(self, format: str, *args) -> None:
        return


def main() -> None:
    host, port = "127.0.0.1", 8765
    server = ThreadingHTTPServer((host, port), DashboardHandler)
    url = f"http://{host}:{port}"
    print(f"Sniper Monitor running at {url}")
    print("Press Ctrl+C to stop the dashboard. The trading bot is unaffected.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
