def subtotal(items):
    return round(sum(i["price"] * i["qty"] for i in items), 2)


def weight_kg(items):
    return sum(i["grams"] * i["qty"] for i in items) / 1000


def discount(amount, coupon):
    if coupon == "SAVE20":
        return round(amount * 0.20, 2)
    if coupon == "TENOFF" and amount >= 30:
        return 10.0
    return 0.0
