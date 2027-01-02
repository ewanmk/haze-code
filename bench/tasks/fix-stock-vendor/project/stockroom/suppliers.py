"""Supplier-specific rules."""


def lead_days(supplier, config):
    return supplier.lead_days or config["default_supplier_lead_days"]


def ordered_for_report(suppliers, config):
    """Preferred supplier first, then by name."""
    preferred = config["preferred_supplier"]
    return sorted(suppliers.values(), key=lambda s: (s.id != preferred, s.name.lower()))


def describe(supplier, config):
    contact = f" <{supplier.email}>" if supplier.email else ""
    return f"{supplier.id}  {supplier.name}{contact}, delivers in {lead_days(supplier, config)} days"
