"""The text reports."""
from . import suppliers as supplier_rules


def money(cents, currency):
    return f"{cents / 100:,.2f} {currency}"


def valuation_rows(catalogue, ledger):
    on_hand = ledger.on_hand()
    rows = []
    for product in catalogue.sorted_products():
        units = on_hand[product.sku]
        rows.append((product.sku, product.category, units, units * product.unit_cost))
    return rows


def valuation(catalogue, ledger, config):
    rows = valuation_rows(catalogue, ledger)
    lines = ["Stock valuation"]
    for sku, category, units, value in rows:
        lines.append(f"{sku:<10} {category:<10} {units:>7} {money(value, config['currency']):>16}")
    total = sum(row[3] for row in rows)
    lines.append(f"{'TOTAL':<29} {money(total, config['currency']):>16}")
    return "\n".join(lines)


def low_stock_rows(catalogue, ledger, orders, config, supplier_id=""):
    """(supplier id, sku, on hand, on order, reorder level), grouped by supplier."""
    on_hand = ledger.on_hand()
    on_order = orders.outstanding()
    wanted = catalogue.supplier(supplier_id).id if supplier_id else None
    rows = []
    for supplier in supplier_rules.ordered_for_report(catalogue.suppliers, config):
        if wanted and supplier.id != wanted:
            continue
        for product in catalogue.products_of(supplier.id):
            level = product.reorder_level * config["low_stock_factor"]
            if on_hand[product.sku] + on_order[product.sku] < level:
                rows.append((supplier.id, product.sku, on_hand[product.sku], on_order[product.sku], product.reorder_level))
    return rows


def low_stock(catalogue, ledger, orders, config, supplier_id=""):
    lines = ["Low stock"]
    current = None
    for supplier, sku, have, coming, level in low_stock_rows(catalogue, ledger, orders, config, supplier_id):
        if supplier != current:
            current = supplier
            lines.append(supplier_rules.describe(catalogue.suppliers[supplier], config))
        lines.append(f"  {sku:<10} have {have:>5}  coming {coming:>5}  reorder at {level}")
    return "\n".join(lines)


def on_order(catalogue, orders):
    lines = ["On order"]
    for order in orders.orders:
        open_lines = [line for line in order.lines if line.outstanding]
        if not open_lines:
            continue
        lines.append(f"{order.number}  {catalogue.suppliers[order.supplier_id].name}  ({order.created})")
        for line in open_lines:
            lines.append(f"  {line.sku:<10} {line.outstanding:>6} of {line.ordered}")
    return "\n".join(lines)
