import pytest

from app.values import calculate_amount, parse_money, parse_quantity


@pytest.mark.parametrize(
    "value",
    ("340000", "340.000", "340,000", "340 000", "340.000 đ", "340000 VND"),
)
def test_money_input_accepts_common_grouping(value):
    assert parse_money(value) == 340_000


@pytest.mark.parametrize("value", ("-1", "34,5.00", "10x", "10000000000001"))
def test_money_input_rejects_invalid_or_out_of_range_values(value):
    with pytest.raises(ValueError):
        parse_money(value)


@pytest.mark.parametrize(("value", "expected"), (("2,5", "2.5"), ("2.5", "2.5"), ("2.5000", "2.5"), ("0", "0")))
def test_quantity_is_exact_and_uses_canonical_decimal_text(value, expected):
    assert parse_quantity(value) == expected


@pytest.mark.parametrize("value", ("2,5.0", "1.23456", "-1", "1e3", "1000000001"))
def test_quantity_rejects_ambiguous_or_out_of_range_values(value):
    with pytest.raises(ValueError):
        parse_quantity(value)


def test_amount_rounding_uses_half_up_for_fractional_dong():
    assert calculate_amount("1.5", 1) == 2
    assert calculate_amount("2.5", 1) == 3


def test_calculated_amount_respects_money_limit():
    with pytest.raises(ValueError):
        calculate_amount("2", 10_000_000_000_000)
