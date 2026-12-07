"""Pure pricing/date helpers: no database, easy to unit test."""
from datetime import date
from decimal import ROUND_CEILING, Decimal

from app.errors import ValidationFailed

MAX_NIGHTS = 90


def count_nights(check_in: date, check_out: date) -> int:
    nights = (check_out - check_in).days
    if nights < 1:
        raise ValidationFailed("check_out must be after check_in")
    if nights > MAX_NIGHTS:
        raise ValidationFailed(f"Stays are limited to {MAX_NIGHTS} nights")
    return nights


def calculate_quote(price_per_night: Decimal, check_in: date, check_out: date) -> Decimal:
    """nights x nightly rate, rounded UP to a whole shilling (STK Push takes whole numbers)."""
    nights = count_nights(check_in, check_out)
    return (Decimal(price_per_night) * nights).to_integral_value(rounding=ROUND_CEILING)
