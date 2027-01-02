from app.store import ORDERS


def handle(request):
    raw = request["params"]["id"]
    order = ORDERS.get(int(raw)) if raw.isdigit() else None
    if order is None:
        return 404, {"error": "no such order"}
    amount = request["body"].get("amount_cents")
    if type(amount) is not int or amount <= 0 or order.refunded_cents + amount > order.total_cents:
        return 400, {"error": "bad amount"}
    order.refunded_cents += amount
    return 200, order.to_dict()
