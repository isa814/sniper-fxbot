"""Risk management helpers.

The V1 function calculates an example lot size from balance, risk percent,
stop-loss distance, and pip value. It does not send orders.
"""


def calculate_risk_amount(balance: float, risk_percent: float) -> float:
    """Calculate how much money is at risk for one simulated trade."""
    if balance <= 0:
        raise ValueError("Balance must be greater than zero.")
    if risk_percent <= 0:
        raise ValueError("Risk percent must be greater than zero.")

    return round(balance * (risk_percent / 100), 2)


def calculate_lot_size(
    account_balance: float,
    risk_percent: float,
    stop_loss_pips: float,
    pip_value_per_lot: float,
) -> float:
    """Calculate lot size based on fixed percentage risk.

    Example:
    A $1,000 account risking 1% with a 20 pip stop and $10 pip value:
    risk amount = $10
    lot size = 10 / (20 * 10) = 0.05 lots
    """
    if account_balance <= 0:
        raise ValueError("Account balance must be greater than zero.")
    if risk_percent <= 0:
        raise ValueError("Risk percent must be greater than zero.")
    if stop_loss_pips <= 0:
        raise ValueError("Stop loss pips must be greater than zero.")
    if pip_value_per_lot <= 0:
        raise ValueError("Pip value per lot must be greater than zero.")

    risk_amount = account_balance * (risk_percent / 100)
    lot_size = risk_amount / (stop_loss_pips * pip_value_per_lot)
    return round(lot_size, 2)
