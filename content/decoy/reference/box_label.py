def box_label(site, year, number):
    if number < 1:
        return ""
    short = site.strip()[:3].upper().ljust(3, "X")
    return f"{short}-{year % 100:02d}-{number:05d}"
