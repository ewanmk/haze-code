from . import sessions

COOKIE_DAYS = 14


def login(user, remember):
    sid = sessions.create(user, remember)
    age = f"; Max-Age={COOKIE_DAYS * 86400}" if remember else ""
    return f"sid={sid}; HttpOnly; Secure{age}"


def current_user(cookies):
    return sessions.lookup(cookies.get("sid", ""))
