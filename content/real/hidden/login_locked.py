def login_locked(failed_times, now):
    return sum(1 for t in failed_times if now - 600 <= t <= now) >= 5
