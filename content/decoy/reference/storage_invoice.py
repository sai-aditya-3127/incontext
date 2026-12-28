from decimal import Decimal, ROUND_HALF_UP


def storage_invoice(boxes, retrievals, prepaid):
    boxes, retrievals = max(boxes, 0), max(retrievals, 0)
    storage = min(boxes, 100) * Decimal("1.20") + max(boxes - 100, 0) * Decimal("0.90")
    if prepaid:
        storage *= Decimal("0.92")
    total = storage + max(retrievals - 5, 0) * Decimal("4.50")
    if total > 0:
        total = max(total, Decimal("25"))
    return float(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
