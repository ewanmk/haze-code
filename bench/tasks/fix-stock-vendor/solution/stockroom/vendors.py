"""Vendor-specific rules."""


def lead_days(vendor, config):
    return vendor.lead_days or config["default_vendor_lead_days"]


def ordered_for_report(vendors, config):
    """Preferred vendor first, then by name."""
    preferred = config["preferred_vendor"]
    return sorted(vendors.values(), key=lambda s: (s.id != preferred, s.name.lower()))


def describe(vendor, config):
    contact = f" <{vendor.email}>" if vendor.email else ""
    return f"{vendor.id}  {vendor.name}{contact}, delivers in {lead_days(vendor, config)} days"
