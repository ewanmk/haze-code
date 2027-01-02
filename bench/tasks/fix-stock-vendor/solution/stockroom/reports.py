"""The text reports."""
from . import vendors as vendor_rules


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


def low_stock_rows(catalogue, ledger, orders, config, vendor_id=""):
    """(vendor id, sku, on hand, on order, reorder level), grouped by vendor."""
    on_hand = ledger.on_hand()
    on_order = orders.outstanding()
    wanted = catalogue.vendor(vendor_id).id if vendor_id else None
    rows = []
    for vendor in vendor_rules.ordered_for_report(catalogue.vendors, config):
        if wanted and vendor.id != wanted:
            continue
        for product in catalogue.products_of(vendor.id):
            level = product.reorder_level * config["low_stock_factor"]
            if on_hand[product.sku] + on_order[product.sku] < level:
                rows.append((vendor.id, product.sku, on_hand[product.sku], on_order[product.sku], product.reorder_level))
    return rows


def low_stock(catalogue, ledger, orders, config, vendor_id=""):
    lines = ["Low stock"]
    current = None
    for vendor, sku, have, coming, level in low_stock_rows(catalogue, ledger, orders, config, vendor_id):
        if vendor != current:
            current = vendor
            lines.append(vendor_rules.describe(catalogue.vendors[vendor], config))
        lines.append(f"  {sku:<10} have {have:>5}  coming {coming:>5}  reorder at {level}")
    return "\n".join(lines)


def on_order(catalogue, orders):
    lines = ["On order"]
    for order in orders.orders:
        open_lines = [line for line in order.lines if line.outstanding]
        if not open_lines:
            continue
        lines.append(f"{order.number}  {catalogue.vendors[order.vendor_id].name}  ({order.created})")
        for line in open_lines:
            lines.append(f"  {line.sku:<10} {line.outstanding:>6} of {line.ordered}")
    return "\n".join(lines)
