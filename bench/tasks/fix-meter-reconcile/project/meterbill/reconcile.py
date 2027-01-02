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


def _open_amount(invoice, matches):
    paid = 0
    for _, number, applied in matches:
        if number == invoice.number:
            paid += applied
    return invoice.total - paid


def match_payments(invoices, payments):
    result = Result()
    for payment in sorted(payments, key=lambda p: (p.paid_on, p.id)):
        target = None
        for reference in references(payment.memo):
            for invoice in invoices:
                if invoice.number == reference and _open_amount(invoice, result.matches) > 0:
                    target = invoice
                    break
            if target:
                break
        if target is None:
            candidates = []
            for invoice in sorted(invoices, key=lambda i: (i.issued, i.number)):
                if (invoice.customer_id == payment.customer_id
                        and invoice.issued <= payment.paid_on
                        and _open_amount(invoice, result.matches) == payment.amount):
                    candidates.append(invoice)
            if candidates:
                target = candidates[0]
        if target is None:
            result.unmatched.append(payment.id)
            continue
        applied = min(_open_amount(target, result.matches), payment.amount)
        if payment.amount > applied:
            result.credit[payment.customer_id] = result.credit.get(payment.customer_id, 0) + payment.amount - applied
        result.matches.append((payment.id, target.number, applied))

    for invoice in invoices:
        if _open_amount(invoice, result.matches) > 0:
            result.open_amounts[invoice.number] = _open_amount(invoice, result.matches)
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
