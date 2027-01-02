import math

from . import settings


def cost(value, kg, zone, postcode, express=False):
    cfg = settings.load()
    remote = cfg["remote_surcharge"] if postcode.startswith(tuple(cfg["remote_prefixes"])) else 0.0
    if value >= cfg["free_shipping_over"] and not express:
        return round(remote, 2)
    extra = max(0, math.ceil(kg) - cfg["included_kg"])
    price = settings.zones()[zone] + extra * cfg["per_extra_kg"]
    if express:
        price *= cfg["express_multiplier"]
    return round(price + remote, 2)
