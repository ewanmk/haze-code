from dataclasses import asdict, dataclass

from .errors import StockError


@dataclass
class Item:
    sku: str
    name: str
    quantity: int
    location: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Item":
        return cls(**data)


def parse_count(text: str, what: str = "quantity", minimum: int = 0) -> int:
    try:
        value = int(text)
    except ValueError:
        raise StockError(f"{what} must be a whole number, not {text!r}") from None
    if value < minimum:
        raise StockError(f"{what} must be at least {minimum}")
    return value
