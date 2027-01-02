from app.routes import create_order, get_order, refund_order

ROUTES = [
    ("POST", "/orders", create_order.handle),
    ("GET", "/orders/{id}", get_order.handle),
    ("POST", "/orders/{id}/refund", refund_order.handle),
]


def dispatch(method, path, body=None):
    for verb, pattern, handle in ROUTES:
        want, got = pattern.split("/"), path.split("/")
        if verb != method or len(want) != len(got):
            continue
        if all(w == g or w.startswith("{") for w, g in zip(want, got)):
            params = {w[1:-1]: g for w, g in zip(want, got) if w.startswith("{")}
            return handle({"params": params, "body": body or {}})
    return 404, {"error": "no such route"}
