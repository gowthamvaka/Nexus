from backend.app.domain import MONEY_RULE_VERSION, markup_minor_units, quote_minor_units


def test_directional_rounding_and_markup():
    assert MONEY_RULE_VERSION == 1
    assert quote_minor_units(100.5, True) == 100
    assert quote_minor_units(100.5, False) == 101
    assert quote_minor_units(100.0000000001, False) == 100
    assert markup_minor_units(101, 105) == 107
