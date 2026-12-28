def reading_room_access(clearance, record_level, embargo_until, today, supervised):
    if not 0 <= clearance <= 4 or not 0 <= record_level <= 4:
        return False
    if record_level == 4:
        return False
    if embargo_until != 0 and today <= embargo_until:
        return False
    return clearance + (1 if supervised else 0) >= record_level
