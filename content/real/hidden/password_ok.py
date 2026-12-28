def password_ok(password, username):
    return (
        10 <= len(password) <= 64
        and any("A" <= c <= "Z" for c in password)
        and any("a" <= c <= "z" for c in password)
        and any("0" <= c <= "9" for c in password)
        and " " not in password
        and (username == "" or username.lower() not in password.lower())
    )
