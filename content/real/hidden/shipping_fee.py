import math


def shipping_fee(weight_kg, express):
    if weight_kg <= 0 or weight_kg > 30:
        return -1.0
    if weight_kg <= 1:
        fee = 5.0
    else:
        fee = 9.0 + 1.5 * max(0, math.ceil(weight_kg - 5))
    return fee * 2 if express else fee
