"""Fork-local display currency conversion (USD values shown as CNY at 7:1)."""

from __future__ import annotations

from decimal import Decimal

USD_TO_CNY = 7.0
CURRENCY_MARK = "¥"


def cny_from_usd(amount: "Decimal | float | int | None") -> Decimal | None:
    if amount is None:
        return None
    value = amount if isinstance(amount, Decimal) else Decimal(str(amount))
    return value * Decimal(str(USD_TO_CNY))
