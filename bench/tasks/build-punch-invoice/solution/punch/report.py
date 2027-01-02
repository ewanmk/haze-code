from . import timeutil
from .money import amount


def in_month(entry: dict, month: str | None) -> bool:
    return not month or entry["start"].startswith(month + "-")


def totals(entries: list[dict], settings, month: str | None = None) -> dict[str, int]:
    out: dict[str, int] = {}
    for e in entries:
        if e["end"] is None or not in_month(e, month):
            continue
        out[e["project"]] = out.get(e["project"], 0) + timeutil.rounded(timeutil.minutes(e), settings.round_minutes)
    return out


def render(entries: list[dict], settings, month: str | None = None, rates=None) -> str:
    rates = rates or {}
    sums = totals(entries, settings, month)
    if not sums:
        return "Nothing logged."
    width = max(len(p) for p in sums)
    lines = []
    for project, mins in sorted(sums.items()):
        line = f"{project.ljust(width)}  {timeutil.hhmm(mins)}"
        if project in rates:
            parts = [timeutil.rounded(timeutil.minutes(e), settings.round_minutes) for e in entries
                     if e["project"] == project and e["end"] and in_month(e, month)]
            line += f"  {sum(amount(m, rates[project]) for m in parts)} {settings.currency}"
        lines.append(line)
    lines.append(f"{'total'.ljust(width)}  {timeutil.hhmm(sum(sums.values()))}")
    return "\n".join(lines)
