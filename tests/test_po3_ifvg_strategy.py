"""Sample tests for the strict PO3+iFVG strategy."""

from __future__ import annotations

import unittest

import pandas as pd

from strategies.po3_ifvg_strategy import (
    detect_accumulation_range,
    detect_fvg,
    detect_ifvg_flip,
    detect_liquidity_sweep,
    confirm_ifvg_retest,
    generate_po3_ifvg_signal,
)


def _candle(time, open_price, high, low, close, volume=140):
    return {
        "time": time,
        "open": open_price,
        "high": high,
        "low": low,
        "close": close,
        "tick_volume": volume,
        "spread": 10,
    }


def bullish_po3_ifvg_candles() -> pd.DataFrame:
    times = pd.date_range("2026-06-15 12:00:00", periods=50, freq="5min")
    rows = []
    for i in range(10):
        rows.append(_candle(times[i], 1.0995, 1.1000, 1.0990, 1.0995))
    for i in range(10, 30):
        rows.append(_candle(times[i], 1.0995, 1.1000, 1.0990, 1.0995))

    rows.append(_candle(times[30], 1.0988, 1.09895, 1.0985, 1.0987, 180))
    rows.append(_candle(times[31], 1.0990, 1.1022, 1.0990, 1.1020, 250))

    for i in range(32, 49):
        rows.append(_candle(times[i], 1.1010, 1.1016, 1.1002, 1.1011))

    rows.append(_candle(times[49], 1.1008, 1.1010, 1.09896, 1.1004, 180))
    return pd.DataFrame(rows)


def bearish_po3_ifvg_candles() -> pd.DataFrame:
    times = pd.date_range("2026-06-15 13:00:00", periods=50, freq="5min")
    rows = []
    for i in range(10):
        rows.append(_candle(times[i], 1.2005, 1.2010, 1.2000, 1.2005))
    for i in range(10, 30):
        rows.append(_candle(times[i], 1.2005, 1.2010, 1.2000, 1.2005))

    rows.append(_candle(times[30], 1.2012, 1.2015, 1.20105, 1.2013, 180))
    rows.append(_candle(times[31], 1.2010, 1.2010, 1.1978, 1.1980, 250))

    for i in range(32, 49):
        rows.append(_candle(times[i], 1.1990, 1.1998, 1.1984, 1.1989))

    rows.append(_candle(times[49], 1.1992, 1.20104, 1.1990, 1.1996, 180))
    return pd.DataFrame(rows)


class TestStrictPo3IfvgStrategy(unittest.TestCase):
    def test_bearish_fvg_flips_to_bullish_ifvg_on_close(self):
        times = pd.date_range("2026-06-15 12:00:00", periods=4, freq="5min")
        candles = pd.DataFrame([
            _candle(times[0], 100.1, 100.5, 100.0, 100.2),
            _candle(times[1], 99.8, 100.1, 99.4, 99.7),
            _candle(times[2], 98.8, 99.0, 98.5, 98.7),
            _candle(times[3], 99.2, 100.4, 99.1, 100.2),
        ])
        sweep = {"direction": "BUY", "position": 2}
        ifvg = detect_ifvg_flip(candles, detect_fvg(candles), sweep)

        self.assertIsNotNone(ifvg)
        self.assertEqual(ifvg["ifvg_type"], "bullish")
        self.assertEqual(ifvg["ifvg_low"], 99.0)
        self.assertEqual(ifvg["ifvg_high"], 100.0)
        self.assertEqual(ifvg["flip_close"], 100.2)
        self.assertEqual(ifvg["flipped_at"], times[3])

    def test_bullish_fvg_flips_to_bearish_ifvg_on_close(self):
        times = pd.date_range("2026-06-15 13:00:00", periods=4, freq="5min")
        candles = pd.DataFrame([
            _candle(times[0], 99.8, 100.0, 99.5, 99.9),
            _candle(times[1], 100.2, 100.5, 99.9, 100.3),
            _candle(times[2], 101.2, 101.5, 101.0, 101.3),
            _candle(times[3], 100.8, 100.9, 99.5, 99.8),
        ])
        sweep = {"direction": "SELL", "position": 2}
        ifvg = detect_ifvg_flip(candles, detect_fvg(candles), sweep)

        self.assertIsNotNone(ifvg)
        self.assertEqual(ifvg["ifvg_type"], "bearish")
        self.assertEqual(ifvg["ifvg_low"], 100.0)
        self.assertEqual(ifvg["ifvg_high"], 101.0)
        self.assertEqual(ifvg["flip_close"], 99.8)

    def test_bullish_retest_allows_atr_tolerance(self):
        times = pd.date_range("2026-06-15 12:00:00", periods=2, freq="1min")
        candles = pd.DataFrame([
            {**_candle(times[0], 101.2, 101.3, 101.1, 101.2), "atr": 1.0},
            {**_candle(times[1], 101.2, 101.4, 101.1, 101.2), "atr": 1.0},
        ])
        ifvg = {
            "direction": "BUY", "ifvg_low": 100.0, "ifvg_high": 101.0,
            "flipped_at": times[0],
        }
        self.assertTrue(confirm_ifvg_retest(candles, ifvg))

    def test_bearish_retest_allows_atr_tolerance(self):
        times = pd.date_range("2026-06-15 13:00:00", periods=2, freq="1min")
        candles = pd.DataFrame([
            {**_candle(times[0], 99.8, 99.9, 99.6, 99.8), "atr": 1.0},
            {**_candle(times[1], 99.8, 99.9, 99.5, 99.8), "atr": 1.0},
        ])
        ifvg = {
            "direction": "SELL", "ifvg_low": 100.0, "ifvg_high": 101.0,
            "flipped_at": times[0],
        }
        self.assertTrue(confirm_ifvg_retest(candles, ifvg))

    def test_xauusd_allows_wider_accumulation_range(self):
        times = pd.date_range("2026-06-15 08:00:00", periods=28, freq="5min")
        accumulation_closes = [100.0, 101.0, 102.0, 103.0, 104.0, 103.0, 102.0, 101.0]
        rows = [
            _candle(times[index], close, close + 0.15, close - 0.15, close)
            for index, close in enumerate(accumulation_closes)
        ]
        rows.extend(_candle(times[index], 101.0, 101.05, 100.95, 101.0) for index in range(8, 28))
        candles = pd.DataFrame(rows)

        standard_range = detect_accumulation_range(candles, symbol="EURUSD")
        gold_range = detect_accumulation_range(candles, symbol="XAUUSD")

        self.assertIsNone(standard_range)
        self.assertIsNotNone(gold_range)
        self.assertGreater(gold_range["range_atr_multiplier"], 4.0)
        self.assertLessEqual(gold_range["range_atr_multiplier"], 5.0)

    def test_reject_when_no_post_flip_retest_exists(self):
        candles = bullish_po3_ifvg_candles()
        candles.loc[49, ["open", "high", "low", "close"]] = [1.1030, 1.1033, 1.1028, 1.1031]
        signal = generate_po3_ifvg_signal(candles, "EURUSD", "M5", directional_bias="BUY")

        self.assertEqual(signal["direction"], "NO_TRADE")
        self.assertFalse(signal["ifvg_retest_confirmed"])
        self.assertIn("retest", signal["rejection_reason"].lower())

    def test_bullish_accumulation_sweep_displacement_ifvg_retest(self):
        candles = bullish_po3_ifvg_candles()
        signal = generate_po3_ifvg_signal(candles, "EURUSD", "M5", directional_bias="BUY")

        self.assertEqual(signal["direction"], "BUY")
        self.assertTrue(signal["accumulation_detected"])
        self.assertTrue(signal["sweep_detected"])
        self.assertTrue(signal["displacement_confirmed"])
        self.assertTrue(signal["ifvg_flip_confirmed"])
        self.assertTrue(signal["ifvg_retest_confirmed"])
        self.assertTrue(signal["bias_valid"])
        self.assertTrue(signal["rr_valid"])
        self.assertGreaterEqual(signal["risk_to_reward"], 2.0)

    def test_bearish_accumulation_sweep_displacement_ifvg_retest(self):
        candles = bearish_po3_ifvg_candles()
        signal = generate_po3_ifvg_signal(candles, "GBPUSD", "M5", directional_bias="SELL")

        self.assertEqual(signal["direction"], "SELL")
        self.assertTrue(signal["accumulation_detected"])
        self.assertTrue(signal["sweep_detected"])
        self.assertTrue(signal["displacement_confirmed"])
        self.assertTrue(signal["ifvg_flip_confirmed"])
        self.assertTrue(signal["ifvg_retest_confirmed"])
        self.assertTrue(signal["bias_valid"])
        self.assertTrue(signal["rr_valid"])

    def test_component_detectors_find_expected_structure(self):
        candles = bullish_po3_ifvg_candles()
        accumulation = detect_accumulation_range(candles)
        sweep = detect_liquidity_sweep(candles, accumulation)
        fvgs = detect_fvg(candles)
        ifvg = detect_ifvg_flip(candles, fvgs, sweep)

        self.assertIsNotNone(accumulation)
        self.assertEqual(sweep["direction"], "BUY")
        self.assertGreater(len(fvgs), 0)
        self.assertEqual(ifvg["direction"], "BUY")

    def test_reject_when_no_sweep_exists(self):
        candles = bullish_po3_ifvg_candles()
        for index in range(30, len(candles)):
            candles.loc[index, "high"] = min(candles.loc[index, "high"], 1.0998)
            candles.loc[index, "low"] = max(candles.loc[index, "low"], 1.0992)
            candles.loc[index, "close"] = 1.0995

        signal = generate_po3_ifvg_signal(candles, "EURUSD", "M5", directional_bias="BUY")

        self.assertEqual(signal["direction"], "NO_TRADE")
        self.assertFalse(signal["sweep_detected"])

    def test_reject_when_no_ifvg_flip_exists(self):
        candles = bullish_po3_ifvg_candles()
        candles.loc[31, "close"] = 1.09897
        candles.loc[31, "high"] = 1.09898

        signal = generate_po3_ifvg_signal(candles, "EURUSD", "M5", directional_bias="BUY")

        self.assertEqual(signal["direction"], "NO_TRADE")
        self.assertFalse(signal["ifvg_flip_confirmed"])

    def test_reject_when_price_remains_inside_accumulation(self):
        candles = bullish_po3_ifvg_candles()
        candles.loc[49, "low"] = 1.0992
        candles.loc[49, "high"] = 1.0998
        candles.loc[49, "close"] = 1.0995

        signal = generate_po3_ifvg_signal(candles, "EURUSD", "M5", directional_bias="BUY")

        self.assertEqual(signal["direction"], "NO_TRADE")
        self.assertIn("accumulation", signal["rejection_reason"].lower())


if __name__ == "__main__":
    unittest.main()
