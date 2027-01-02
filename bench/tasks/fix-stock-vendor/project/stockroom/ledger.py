"""The movement ledger: the only source of truth for what is on the shelf."""
from collections import Counter


class Ledger:
    def __init__(self, store):
        self.store = store
        self.movements = store.load_movements()
        self.keys = {m.key for m in self.movements if m.key}

    def record(self, movement):
        """Book a movement. Returns False if this delivery line is already booked."""
        if movement.key:
            if movement.key in self.keys:
                return False
            self.keys.add(movement.key)
        self.movements.append(movement)
        return True

    def save(self):
        self.store.save_movements(self.movements)

    def on_hand(self):
        totals = Counter()
        for movement in self.movements:
            totals[movement.sku] += movement.quantity
        return totals

    def history(self, sku):
        return sorted((m for m in self.movements if m.sku == sku), key=lambda m: m.date)
