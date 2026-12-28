from decimal import Decimal, ROUND_HALF_UP


def checkout_total(items, coupon):
    if any(price < 0 or quantity < 1 for price, quantity in items):
        return -1.0
    total = sum((Decimal(str(price)) * quantity for price, quantity in items), Decimal(0))
    if coupon == "SAVE10":
        total *= Decimal("0.90")
    elif coupon == "SAVE20" and total >= 100:
        total *= Decimal("0.80")
    return float(total.quantize(Decimal("0.01"), ROUND_HALF_UP))
