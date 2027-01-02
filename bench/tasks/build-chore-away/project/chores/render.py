import datetime


def text(schedule) -> str:
    lines = []
    for week, pairs in schedule:
        lines.append(f"Week of {week.isoformat()}")
        lines.extend(f"  {task}: {member}" for task, member in pairs)
    return "\n".join(lines)


def ics(schedule) -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//chores//EN"]
    for week, pairs in schedule:
        for task, member in pairs:
            lines += ["BEGIN:VEVENT", f"UID:{week.isoformat()}-{task}@chores",
                      f"DTSTART;VALUE=DATE:{week.strftime('%Y%m%d')}",
                      f"DTEND;VALUE=DATE:{(week + datetime.timedelta(days=7)).strftime('%Y%m%d')}",
                      f"SUMMARY:{task} ({member})", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
