from app.store import ORDERS


def handle(request):
    raw = request["params"]["id"]
    order = ORDERS.get(int(raw)) if raw.isdigit() else None
    if order is None:
        return 404, {"error": "no such order"}
    return 200, order.to_dict()
