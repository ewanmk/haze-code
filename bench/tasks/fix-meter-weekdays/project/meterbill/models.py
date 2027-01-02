"""Plain records used across the package. Money is always an integer number of cents."""
from dataclasses import asdict, dataclass, field
from datetime import date, datetime

EVENT_KINDS = ("day_pass", "room_minutes", "print_pages", "locker_day")


@dataclass(frozen=True)
class Customer:
    id: str
    name: str
    utc_offset: str = "+00:00"
    plan: str = "flex"
    email: str = ""

    @classmethod
    def from_dict(cls, data):
        return cls(
            id=data["id"],
            name=data["name"],
            utc_offset=data.get("utc_offset", "+00:00"),
            plan=data.get("plan", "flex"),
            email=data.get("email", ""),
        )


@dataclass(frozen=True)
class Event:
    id: str
    customer_id: str
    kind: str
    quantity: int
    at: datetime  # aware, UTC

    def to_dict(self):
        data = asdict(self)
        data["at"] = self.at.strftime("%Y-%m-%dT%H:%M:%SZ")
        return data


@dataclass
class Invoice:
    number: str
    customer_id: str
    period: str  # "2026-03"
    issued: date
    due: date
    total: int
    lines: list = field(default_factory=list)

    def to_dict(self):
        data = asdict(self)
        data["issued"] = self.issued.isoformat()
        data["due"] = self.due.isoformat()
        return data

    @classmethod
    def from_dict(cls, data):
        data = dict(data)
        data["issued"] = date.fromisoformat(data["issued"])
        data["due"] = date.fromisoformat(data["due"])
        return cls(**data)


@dataclass(frozen=True)
class Payment:
    id: str
    customer_id: str
    amount: int
    paid_on: date
    memo: str = ""
