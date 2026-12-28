from decimal import Decimal, ROUND_HALF_UP


def refund_amount(price, days_since_purchase):
    if price < 0 or days_since_purchase < 0 or days_since_purchase > 30:
        return 0.0
    share = Decimal("1") if days_since_purchase <= 14 else Decimal("0.5")
    return float((Decimal(str(price)) * share).quantize(Decimal("0.01"), ROUND_HALF_UP))
