from app.store import ORDERS
from generated.models import Order


def handle(request):
    body = request["body"]
    total = body.get("total_cents")
    if not body.get("customer") or type(total) is not int or total <= 0:
        return 400, {"error": "customer and a positive total_cents are required"}
    order = Order(id=len(ORDERS) + 1, customer=body["customer"], total_cents=total)
    ORDERS[order.id] = order
    return 201, order.to_dict()
