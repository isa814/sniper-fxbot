"""Smart Money Concepts placeholder engine.

V1 includes function names and safe placeholder behavior only. The goal is to
prepare the project structure before implementing real SMC rules.
"""

import pandas as pd


def detect_bos(candles: pd.DataFrame) -> str:
    """Placeholder for Break of Structure detection."""
    return "BOS placeholder - not implemented yet"


def detect_choch(candles: pd.DataFrame) -> str:
    """Placeholder for Change of Character detection."""
    return "CHOCH placeholder - not implemented yet"


def detect_liquidity_sweep(candles: pd.DataFrame) -> str:
    """Placeholder for liquidity sweep detection."""
    return "Liquidity sweep placeholder - not implemented yet"


def detect_order_block(candles: pd.DataFrame) -> str:
    """Placeholder for order block detection."""
    return "Order block placeholder - not implemented yet"


def detect_fvg(candles: pd.DataFrame) -> str:
    """Placeholder for Fair Value Gap detection."""
    return "FVG placeholder - not implemented yet"


def run_smc_checks(candles: pd.DataFrame) -> dict[str, str]:
    """Run all V1 SMC placeholder checks."""
    return {
        "BOS": detect_bos(candles),
        "CHOCH": detect_choch(candles),
        "Liquidity Sweep": detect_liquidity_sweep(candles),
        "Order Block": detect_order_block(candles),
        "FVG": detect_fvg(candles),
    }
