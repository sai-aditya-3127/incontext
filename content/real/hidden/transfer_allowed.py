from decimal import Decimal


def transfer_allowed(balance, amount, sent_today):
    balance, amount, sent_today = (Decimal(str(v)) for v in (balance, amount, sent_today))
    return 0 < amount <= balance and sent_today + amount <= 1000
