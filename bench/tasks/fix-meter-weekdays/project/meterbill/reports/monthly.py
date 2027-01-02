"""Month overview across all members."""
from .. import format as fmt
from .. import pricing, usage


def monthly_rows(store, period):
    rows = []
    for customer in sorted(store.customers().values(), key=lambda c: c.id):
        totals = usage.for_month(store.events(customer.id), customer, period)
        value = pricing.plan_for(customer.plan)["base"]
        value += sum(pricing.charge(customer.plan, kind, qty) for kind, qty in totals.items())
        rows.append({"customer": customer.id, "name": customer.name, "plan": customer.plan, "net": value, **totals})
    return rows


def render(store, config, period):
    rows = monthly_rows(store, period)
    body = [[r["customer"], r["name"], r["plan"], fmt.money(r["net"], config.currency)] for r in rows]
    total = sum(r["net"] for r in rows)
    body.append(["", "All members", "", fmt.money(total, config.currency)])
    return fmt.heading(f"Net usage {period}", config.report_width) + "\n" + fmt.table(
        ["Id", "Name", "Plan", "Net"], body, right=(3,))
