from . import report, timeutil
from .money import amount


def lines(entries, settings, project, month):
    rows = []
    for e in sorted(entries, key=lambda e: e["start"]):
        if e["project"] == project and e["end"] and report.in_month(e, month):
            mins = timeutil.rounded(timeutil.minutes(e), settings.round_minutes)
            rows.append((e["start"][:10], mins, e["note"]))
    return rows


def render(entries, rate, settings, project, month):
    rows = lines(entries, settings, project, month)
    out = [f"Invoice: {project} {month} @ {rate} {settings.currency}/h"]
    for day, mins, note in rows:
        out.append(f"{day}  {timeutil.hhmm(mins)}  {amount(mins, rate)} {settings.currency}  {note}".rstrip())
    total = sum(r[1] for r in rows)
    money = sum((amount(r[1], rate) for r in rows), start=amount(0, rate))
    out.append(f"TOTAL  {timeutil.hhmm(total)}  {money} {settings.currency}")
    return "\n".join(out)
