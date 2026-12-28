def retention_end_year(closed_year, category, on_hold):
    if on_hold:
        return 0
    years = {"general": 3, "finance": 7, "personnel": 10}
    return closed_year + years.get(category.strip().lower(), 10) + 1
