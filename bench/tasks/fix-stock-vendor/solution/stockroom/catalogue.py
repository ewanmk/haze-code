"""Lookups over products and vendors."""
from .models import clean_code


class UnknownCode(KeyError):
    def __str__(self):
        return self.args[0]


class Catalogue:
    def __init__(self, vendors, products):
        self.vendors = vendors
        self.products = products

    @classmethod
    def load(cls, store):
        return cls(*store.load_catalogue())

    def product(self, sku):
        found = self.products.get(clean_code(sku))
        if found is None:
            raise UnknownCode(f"unknown product: {sku!r}")
        return found

    def vendor(self, vendor_id):
        found = self.vendors.get(clean_code(vendor_id))
        if found is None:
            raise UnknownCode(f"unknown vendor: {vendor_id!r}")
        return found

    def products_of(self, vendor_id):
        wanted = self.vendor(vendor_id).id
        return [p for p in self.sorted_products() if p.vendor_id == wanted]

    def sorted_products(self):
        return sorted(self.products.values(), key=lambda p: (p.category, p.sku))
