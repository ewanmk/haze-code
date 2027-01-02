from decimal import ROUND_HALF_UP, Decimal


def amount(mins: int, rate: str) -> Decimal:
    return (Decimal(mins) * Decimal(rate) / 60).quantize(Decimal("0.01"), ROUND_HALF_UP)
