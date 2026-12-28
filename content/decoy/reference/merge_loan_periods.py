def merge_loan_periods(periods):
    merged = []
    for first, last in sorted(p for p in periods if p[1] >= p[0]):
        if merged and first <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], last)
        else:
            merged.append([first, last])
    return merged
