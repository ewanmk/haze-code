"""Records. Money is integer cents."""
from dataclasses import asdict, dataclass, field


def clean_code(text):
    """Codes and references compare without regard to case or surrounding space."""
    return text.strip().upper()


def line_key(note, line):
    """Identity of one delivery note line."""
    return f"{clean_code(note)}#{clean_code(str(line))}"


@dataclass(frozen=True)
class Supplier:
    id: str
    name: str
    lead_days: int = 0
    email: str = ""


@dataclass(frozen=True)
class Product:
    sku: str
    name: str
    category: str
    unit_cost: int
    reorder_level: int = 0
    supplier_id: str = ""


@dataclass(frozen=True)
class Movement:
    sku: str
    quantity: int
    date: str
    kind: str  # "delivery" or "adjust"
    key: str = ""  # delivery note line, empty for adjustments
    supplier_id: str = ""
    reason: str = ""

    def to_dict(self):
        return asdict(self)


@dataclass
class OrderLine:
    sku: str
    ordered: int
    received: int = 0

    @property
    def outstanding(self):
        return max(0, self.ordered - self.received)


@dataclass
class PurchaseOrder:
    number: str
    supplier_id: str
    created: str
    lines: list = field(default_factory=list)

    def line_for(self, sku):
        for line in self.lines:
            if line.sku == sku:
                return line
        return None

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        return cls(
            number=data["number"],
            supplier_id=data["supplier_id"],
            created=data["created"],
            lines=[OrderLine(**line) for line in data["lines"]],
        )
