from collections import Counter


def counts(data: dict, schedule) -> str:
    total = Counter(member for _, pairs in schedule for _, member in pairs)
    return "\n".join(f"{member}: {total[member]}" for member in data["members"])
