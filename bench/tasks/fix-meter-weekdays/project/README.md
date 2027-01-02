# meterbill

Billing for a small chain of coworking sites. Door readers and meeting room panels export usage as CSV,
we import it, and from that come the weekly usage report, the monthly invoices and the bank reconciliation.

## Commands

    python -m meterbill.cli --data data import data/usage.csv
    python -m meterbill.cli --data data weekly C001 2026-03-02
    python -m meterbill.cli --data data invoice C001 2026-03
    python -m meterbill.cli --data data reconcile data/bank.csv
    python -m meterbill.cli --data data statement C001

## Time

Every member has a home site with a fixed UTC offset (`utc_offset` in `customers.json`, for example `-05:00`).
A member's days, weeks and months are always counted in that local time.

Events are stored in UTC. The readers are not consistent about what they export:

* newer panels write UTC with a `Z` (`2026-03-02T23:30:00Z`)
* some write local time with an explicit offset (`2026-03-02T18:30:00-05:00`), with or without fractions of a second
* the old door readers write plain local time with no zone at all (`2026-03-02 18:30:00`).
  Plain times are the member's local time.

## Reconciliation

Payments are applied in date order (then by payment id). A payment whose memo names an open invoice
(`INV-000123`, any case, dash or space optional) goes to that invoice. Otherwise it goes to the oldest open invoice of
the same customer whose open amount equals the payment exactly and that was issued on or before the payment date.
Otherwise it stays unmatched. Paying more than the open amount closes the invoice and reports the rest as credit.
