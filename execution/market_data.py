"""Market data helpers for fetching OHLC candles from MetaTrader 5."""

import pandas as pd
import MetaTrader5 as mt5


def fetch_ohlc_data(symbol: str, timeframe: int, candle_count: int = 300) -> pd.DataFrame:
    """Fetch OHLC candle data for a symbol from MT5.

    Returns an empty DataFrame if MT5 cannot provide data.
    """
    try:
        selected = mt5.symbol_select(symbol, True)
        if not selected:
            print(f"Could not select symbol {symbol}: {mt5.last_error()}")
            return pd.DataFrame()

        rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, candle_count)
        if rates is None or len(rates) == 0:
            print(f"No rates returned for {symbol}: {mt5.last_error()}")
            return pd.DataFrame()

        candles = pd.DataFrame(rates)
        candles["time"] = pd.to_datetime(candles["time"], unit="s")
        return candles
    except Exception as error:
        print(f"Error while fetching OHLC data for {symbol}: {error}")
        return pd.DataFrame()
