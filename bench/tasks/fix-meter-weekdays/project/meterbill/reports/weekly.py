"""Usage per local day for one week."""
from .. import format as fmt
from .. import timeutil, usage
from ..models import EVENT_KINDS


def weekly_rows(store, config, customer_id, any_day):
    customer = store.customer(customer_id)
    days = timeutil.week_days(any_day, config.week_starts_on)
    rows = []
    for day, counts in usage.for_days(store.events(customer_id), customer, days):
        rows.append({"day": day, **{kind: counts[kind] for kind in EVENT_KINDS}})
    return rows


def render(store, config, customer_id, any_day):
    customer = store.customer(customer_id)
    rows = weekly_rows(store, config, customer_id, any_day)
    title = f"Week of {rows[0]['day'].isoformat()} for {customer.name}"
    body = [[r["day"].strftime("%a %d.%m.")] + [r[k] for k in EVENT_KINDS] for r in rows]
    body.append(["Total"] + [sum(r[k] for r in rows) for k in EVENT_KINDS])
    headers = ["Day", "Passes", "Room min", "Pages", "Lockers"]
    return fmt.heading(title, config.report_width) + "\n" + fmt.table(headers, body, right=(1, 2, 3, 4))
