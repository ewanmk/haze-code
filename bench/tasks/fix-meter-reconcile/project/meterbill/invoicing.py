"""Monthly invoices."""
from datetime import timedelta

from . import pricing, timeutil, usage
from .models import Invoice


def build_lines(customer, totals):
    plan = pricing.plan_for(customer.plan)
    lines = []
    if plan["base"]:
        lines.append({"label": f"{customer.plan.title()} membership", "quantity": 1, "amount": plan["base"]})
    for kind, label in pricing.LABELS.items():
        quantity = totals[kind]
        if quantity:
            lines.append({"label": label, "quantity": quantity, "amount": pricing.charge(customer.plan, kind, quantity)})
    return lines


def create_invoice(store, config, customer_id, period):
    customer = store.customer(customer_id)
    for existing in store.invoices():
        if existing.customer_id == customer_id and existing.period == period:
            return existing
    totals = usage.for_month(store.events(customer_id), customer, period)
    lines = build_lines(customer, totals)
    net = sum(line["amount"] for line in lines)
    tax = pricing.tax_on(net, config.tax_rate_percent)
    if tax:
        lines.append({"label": f"Tax {config.tax_rate_percent}%", "quantity": 1, "amount": tax})
    issued = timeutil.month_end(period) + timedelta(days=1)
    invoice = Invoice(
        number=store.next_invoice_number(),
        customer_id=customer_id,
        period=period,
        issued=issued,
        due=issued + timedelta(days=config.invoice_due_days),
        total=net + tax,
        lines=lines,
    )
    store.save_invoice(invoice)
    return invoice
