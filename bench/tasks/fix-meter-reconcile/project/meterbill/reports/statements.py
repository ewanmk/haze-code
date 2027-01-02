"""Account statement: every invoice of a member with what is still open."""
from .. import format as fmt
from .. import reconcile


def statement(store, config, customer_id, payments=()):
    customer = store.customer(customer_id)
    invoices = [i for i in store.invoices() if i.customer_id == customer_id]
    result = reconcile.match_payments(invoices, [p for p in payments if p.customer_id == customer_id])
    rows = []
    for invoice in sorted(invoices, key=lambda i: i.number):
        owed = result.open_amounts.get(invoice.number, 0)
        rows.append([
            invoice.number,
            invoice.period,
            invoice.due.isoformat(),
            fmt.money(invoice.total, config.currency),
            fmt.money(owed, config.currency),
        ])
    head = fmt.heading(f"{config.company_name}: statement for {customer.name}", config.report_width)
    return head + "\n" + fmt.table(["Invoice", "Period", "Due", "Total", "Open"], rows, right=(3, 4))
