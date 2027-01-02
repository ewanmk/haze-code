"""Lookups over products and suppliers."""
from .models import clean_code


class UnknownCode(KeyError):
    def __str__(self):
        return self.args[0]


class Catalogue:
    def __init__(self, suppliers, products):
        self.suppliers = suppliers
        self.products = products

    @classmethod
    def load(cls, store):
        return cls(*store.load_catalogue())

    def product(self, sku):
        found = self.products.get(clean_code(sku))
        if found is None:
            raise UnknownCode(f"unknown product: {sku!r}")
        return found

    def supplier(self, supplier_id):
        found = self.suppliers.get(clean_code(supplier_id))
        if found is None:
            raise UnknownCode(f"unknown supplier: {supplier_id!r}")
        return found

    def products_of(self, supplier_id):
        wanted = self.supplier(supplier_id).id
        return [p for p in self.sorted_products() if p.supplier_id == wanted]

    def sorted_products(self):
        return sorted(self.products.values(), key=lambda p: (p.category, p.sku))
