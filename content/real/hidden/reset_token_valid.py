def reset_token_valid(issued_at, now, used):
    return not used and 0 <= now - issued_at <= 900
