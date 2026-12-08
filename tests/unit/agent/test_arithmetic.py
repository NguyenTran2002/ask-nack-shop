from typing import get_args

import pytest

from nackshop.agent.arithmetic import (
    CALCULATE_DESCRIPTION,
    CONVERT_UNITS_DESCRIPTION,
    ArithmeticInputError,
    calculate,
    convert_units,
)
from nackshop.contracts.tools import (
    CalculateInput,
    CalculateOp,
    ConvertUnitsInput,
)


@pytest.mark.parametrize(
    ("op", "values", "expected"),
    [
        ("sum", [33.81, 38.13], 71.94),
        ("difference", [41.92, 33.81], 8.11),
        ("product", [2, 19.99], 39.98),
        ("ratio", [10, 4], 2.5),
        ("percent_of", [6, 40], 15.0),
        ("percent_change", [33.81, 41.92], 100 * (41.92 - 33.81) / 33.81),
        ("discount", [40, 15], 34.0),
        ("min", [10, 20, 30, 40], 10),
        ("max", [10, 20, 30, 40], 40),
        ("mean", [10, 20, 30, 40], 25),
        ("median", [10, 20, 30, 40], 25),
    ],
)
def test_calculate_ops(op, values, expected):
    out = calculate(CalculateInput(op=op, values=values))
    assert out.result == pytest.approx(expected, abs=1e-9) and out.op == op
    assert out.values == [float(v) for v in values]


@pytest.mark.parametrize(
    ("op", "values"),
    [
        ("difference", [1, 2, 3]),
        ("ratio", [1, 0]),
        ("percent_of", [1, 0]),
        ("percent_change", [0, 5]),
        ("discount", [40, 120]),
        ("product", [1e308, 10]),
    ],
)
def test_calculate_refuses_with_a_readable_message(op, values):
    with pytest.raises(ArithmeticInputError, match=op):
        calculate(CalculateInput(op=op, values=values))


@pytest.mark.parametrize(
    ("value", "src", "dst", "expected"),
    [
        (12, "inches", "cm", 30.48),
        (1, "lb", "g", 453.59237),
        (1, "gallon", "l", 3.785411784),
        (100, "C", "F", 212.0),
        (32, "f", "c", 0.0),
        (0, "c", "k", 273.15),
        (8, "fl oz", "cup", 1.0),
    ],
)
def test_convert_units(value, src, dst, expected):
    out = convert_units(ConvertUnitsInput(value=value, from_unit=src, to_unit=dst))
    assert out.result == pytest.approx(expected, rel=1e-12, abs=1e-12)


def test_convert_units_reports_canonical_names():
    out = convert_units(ConvertUnitsInput(value=8, from_unit="Fluid Ounces", to_unit="Cups"))
    assert (out.from_unit, out.to_unit, out.value) == ("fl_oz", "cup", 8)


def test_convert_units_refuses_across_dimensions_unknown_units_and_below_absolute_zero():
    for args in [(1, "kg", "cm"), (1, "furlong", "m"), (-500, "c", "f")]:
        with pytest.raises(ArithmeticInputError):
            convert_units(ConvertUnitsInput(value=args[0], from_unit=args[1], to_unit=args[2]))


def test_convert_units_refusal_lists_supported_units():
    with pytest.raises(ArithmeticInputError, match="fl_oz"):
        convert_units(ConvertUnitsInput(value=1, from_unit="furlong", to_unit="m"))


def test_descriptions_state_every_op_and_unit():
    assert all(op in CALCULATE_DESCRIPTION for op in get_args(CalculateOp))
    assert "fl_oz" in CONVERT_UNITS_DESCRIPTION and "gallon" in CONVERT_UNITS_DESCRIPTION
