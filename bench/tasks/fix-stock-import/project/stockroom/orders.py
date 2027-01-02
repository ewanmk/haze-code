"""Purchase orders."""
from collections import Counter

from .models import OrderLine, PurchaseOrder, clean_code


class OrderBook:
    def __init__(self, store):
        self.store = store
        self.orders = store.load_orders()

    def save(self):
        self.store.save_orders(self.orders)

    def find(self, number):
        wanted = clean_code(number)
        for order in self.orders:
            if order.number == wanted:
                return order
        return None

    def create(self, catalogue, supplier_id, quantities, today):
        supplier = catalogue.supplier(supplier_id)
        lines = []
        for sku, quantity in quantities.items():
            product = catalogue.product(sku)
            if quantity <= 0:
                raise ValueError(f"{product.sku}: quantity must be positive")
            lines.append(OrderLine(product.sku, quantity))
        order = PurchaseOrder(f"PO-{len(self.orders) + 1:04d}", supplier.id, today, lines)
        self.orders.append(order)
        return order

    def receive(self, number, sku, quantity):
        """Count delivered goods against an order. Returns a warning or None."""
        order = self.find(number)
        if order is None:
            return f"unknown purchase order {number!r}"
        line = order.line_for(sku)
        if line is None:
            return f"{order.number} has no line for {sku}"
        line.received += quantity
        return None

    def outstanding(self):
        """{sku: units ordered but not yet delivered}"""
        totals = Counter()
        for order in self.orders:
            for line in order.lines:
                totals[line.sku] += line.outstanding
        return totals
