import json
import sys

from . import cart, shipping


def total(order):
    goods = cart.subtotal(order["items"])
    off = cart.discount(goods, order.get("coupon"))
    ship = shipping.cost(goods, cart.weight_kg(order["items"]), order["zone"], order["postcode"],
                         order.get("express", False))
    return {"goods": goods, "discount": off, "shipping": ship, "total": round(goods - off + ship, 2)}


if __name__ == "__main__":
    print(total(json.loads(open(sys.argv[1]).read())))
