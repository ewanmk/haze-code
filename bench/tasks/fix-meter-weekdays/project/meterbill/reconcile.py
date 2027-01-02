"""Match bank payments to invoices. The rules are described in the README."""
import csv
import re
from dataclasses import dataclass, field
from datetime import date

from .models import Payment

_REFERENCE = re.compile(r"\bINV[\s-]?(\d{6})\b", re.IGNORECASE)


@dataclass
class Result:
    matches: list = field(default_factory=list)  # (payment id, invoice number, applied cents)
    unmatched: list = field(default_factory=list)  # payment ids
    credit: dict = field(default_factory=dict)  # customer id -> cents paid too much
    open_amounts: dict = field(default_factory=dict)  # invoice number -> cents still open


def references(memo):
    return [f"INV-{digits}" for digits in _REFERENCE.findall(memo or "")]


def match_payments(invoices, payments):
    result = Result()
    by_number = {invoice.number: invoice for invoice in invoices}
    still_open = {invoice.number: invoice.total for invoice in invoices}
    # (customer, open amount) -> invoice numbers, so a payment never has to scan every invoice
    by_amount = {}
    for invoice in invoices:
        by_amount.setdefault((invoice.customer_id, invoice.total), set()).add(invoice.number)

    def age(number):
        return by_number[number].issued, number

    for payment in sorted(payments, key=lambda p: (p.paid_on, p.id)):
        target = next((n for n in references(payment.memo) if still_open.get(n, 0) > 0), None)
        if target is None:
            candidates = [
                n for n in by_amount.get((payment.customer_id, payment.amount), ())
                if by_number[n].issued <= payment.paid_on and still_open[n] > 0
            ]
            target = min(candidates, key=age, default=None)
        if target is None:
            result.unmatched.append(payment.id)
            continue
        owed = still_open[target]
        applied = min(owed, payment.amount)
        customer = by_number[target].customer_id
        by_amount[(customer, owed)].discard(target)
        still_open[target] = owed - applied
        if still_open[target]:
            by_amount.setdefault((customer, still_open[target]), set()).add(target)
        if payment.amount > applied:
            result.credit[payment.customer_id] = result.credit.get(payment.customer_id, 0) + payment.amount - applied
        result.matches.append((payment.id, target, applied))

    result.open_amounts = {n: amount for n, amount in still_open.items() if amount > 0}
    return result


def parse_amount(text):
    """'1,234.50' -> 123450"""
    cleaned = text.strip().replace(",", "")
    whole, _, cents = cleaned.partition(".")
    return int(whole) * 100 + int((cents + "00")[:2])


def load_payments(path):
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return [
            Payment(
                id=row["payment_id"],
                customer_id=row["customer_id"],
                amount=parse_amount(row["amount"]),
                paid_on=date.fromisoformat(row["date"]),
                memo=row.get("memo", ""),
            )
            for row in csv.DictReader(handle)
        ]
