"""Position sizing for XAU/USD (1.00 standard lot = 100 oz by default)."""

from __future__ import annotations

import math


def position_size(
    balance: float, risk_pct: float, entry: float, sl: float,
    contract_size_oz: float = 100.0, lot_step: float = 0.01,
) -> dict:
    """
    Size a position so that hitting the stop loses `risk_pct` % of `balance`.

    P/L per lot for a $1 move = contract_size_oz dollars, so
        lots = risk_amount / (|entry - sl| * contract_size_oz)
    Lots are rounded DOWN to the broker step so risk never exceeds the target.
    """
    if balance <= 0 or risk_pct <= 0:
        raise ValueError("balance and risk_pct must be positive")
    distance = abs(entry - sl)
    if distance <= 0:
        raise ValueError("entry and stop loss must differ")
    risk_amount = balance * risk_pct / 100
    raw_lots = risk_amount / (distance * contract_size_oz)
    lots = math.floor(raw_lots / lot_step) * lot_step
    return {
        "risk_amount": round(risk_amount, 2),
        "sl_distance": round(distance, 2),
        "ounces": round(risk_amount / distance, 2),
        "lots_exact": round(raw_lots, 4),
        "lots": round(lots, 2),
        "actual_risk": round(lots * distance * contract_size_oz, 2),
        "below_min_lot": lots < lot_step,
    }
