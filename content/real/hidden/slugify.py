def slugify(title):
    kept = "".join(c if "a" <= c <= "z" or "0" <= c <= "9" else " " for c in title.lower())
    return "-".join(kept.split())[:40].rstrip("-") or "untitled"
