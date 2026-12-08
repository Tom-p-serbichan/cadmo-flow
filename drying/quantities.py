from decimal import Decimal


GRAMS_PER_KILOGRAM = Decimal("1000")

HARVEST_UNIT_GRAMS = {
    "g": Decimal("1"),
    "kg": GRAMS_PER_KILOGRAM,
    "tonne": Decimal("1000000"),
}

DRIED_UNIT_GRAMS = {
    "g": Decimal("1"),
    "kg": GRAMS_PER_KILOGRAM,
}


def harvest_quantity_in_grams(quantity, unit):
    return _quantity_in_grams(quantity, unit, HARVEST_UNIT_GRAMS)


def dried_quantity_in_grams(quantity, unit):
    return _quantity_in_grams(quantity, unit, DRIED_UNIT_GRAMS)


def sale_quantity_in_grams(quantity, unit):
    return _quantity_in_grams(quantity, unit, DRIED_UNIT_GRAMS)


def grams_in_dried_unit(quantity_grams, unit):
    multiplier = DRIED_UNIT_GRAMS.get(unit)
    if multiplier is None:
        raise ValueError(f"Unsupported dried quantity unit: {unit}")
    return Decimal(quantity_grams) / multiplier


def _quantity_in_grams(quantity, unit, conversion):
    multiplier = conversion.get(unit)
    if multiplier is None:
        raise ValueError(f"Unsupported quantity unit: {unit}")
    return Decimal(quantity) * multiplier
