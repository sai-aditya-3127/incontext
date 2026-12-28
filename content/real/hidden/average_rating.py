from decimal import Decimal, ROUND_HALF_UP


def average_rating(ratings):
    kept = [Decimal(str(r)) for r in ratings if 1 <= r <= 5]
    if not kept:
        return 0.0
    return float((sum(kept) / len(kept)).quantize(Decimal("0.1"), ROUND_HALF_UP))
