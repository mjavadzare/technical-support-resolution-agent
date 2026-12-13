"""Token-only accounting from explicit rate snapshots; no commercial price assumptions."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext


def rate(value):
    if not isinstance(value, str):
        raise ValueError("Rates must be exact decimal strings.")
    try:
        amount = Decimal(value)
    except InvalidOperation:
        raise ValueError("Invalid decimal rate.") from None
    if not amount.is_finite() or amount < 0:
        raise ValueError("Rates must be finite and nonnegative.")
    return amount


@dataclass(frozen=True)
class RateCard:
    model: str
    effective_date: str
    input_usd_per_million: str
    cached_input_usd_per_million: str
    output_usd_per_million: str
    source: str
    currency: str = "USD"

    def __post_init__(self):
        if not self.model or not self.source or self.currency != "USD":
            raise ValueError("A model, rate source and USD currency are required.")
        date.fromisoformat(self.effective_date)
        for value in [
            self.input_usd_per_million,
            self.cached_input_usd_per_million,
            self.output_usd_per_million,
        ]:
            rate(value)


def cost_summary(calls, rate_card=None, *, verified_resolutions=0):
    with localcontext() as context:
        context.prec = 80
        return _cost_summary(calls, rate_card, verified_resolutions=verified_resolutions)


def _cost_summary(calls, rate_card=None, *, verified_resolutions=0):
    """Unknown usage, unresolved model IDs or absent prices never become zero cost."""
    if type(verified_resolutions) is not int or verified_resolutions < 0:
        raise ValueError("Verified resolution count must be a nonnegative integer.")
    missing_usage = unpriced = 0
    known = Decimal(0)
    totals = {"input_tokens": 0, "cached_tokens": 0, "output_tokens": 0}
    for call in calls:
        values = [call.get(key) for key in totals]
        if any(value is None for value in values):
            missing_usage += 1
            continue
        if any(type(value) is not int or value < 0 for value in values) or values[1] > values[0]:
            raise ValueError("Invalid provider usage counters.")
        for key, value in zip(totals, values, strict=True):
            totals[key] += value
        if rate_card is None or call.get("model") != rate_card.model:
            unpriced += 1
            continue
        input_tokens, cached_tokens, output_tokens = values
        known += (
            (input_tokens - cached_tokens) * rate(rate_card.input_usd_per_million)
            + cached_tokens * rate(rate_card.cached_input_usd_per_million)
            + output_tokens * rate(rate_card.output_usd_per_million)
        ) / Decimal(1_000_000)
    available = missing_usage == unpriced == 0
    return {
        "calls": len(calls),
        "missing_usage_calls": missing_usage,
        "unpriced_calls": unpriced,
        "usage_totals": totals if missing_usage == 0 else None,
        "known_usage_subtotal_usd": format(known, "f"),
        "total_model_cost_usd": format(known, "f") if available else None,
        "verified_resolutions": verified_resolutions,
        "cost_per_verified_resolution_usd": format(known / verified_resolutions, "f")
        if available and verified_resolutions
        else None,
        "infrastructure_cost_usd": None,
        "scope": "Provider-reported token usage only, including failed/escalated cases; output already includes provider-counted reasoning tokens.",
    }
