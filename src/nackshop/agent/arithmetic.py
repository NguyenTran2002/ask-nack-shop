"""`calculate` and `convert_units`: the main agent's arithmetic (ARCHITECTURE.md 7.2).

Any number in an answer that is not copied from a record must come from one of these tools.
Plain float math; a result that is not finite is refused. `ArithmeticInputError` messages are
written for the model to read and fix its next call.
"""

import math
import statistics
from collections.abc import Callable, Sequence

from nackshop.contracts.tools import (
    CalculateInput,
    CalculateOutput,
    ConvertUnitsInput,
    ConvertUnitsOutput,
)


class ArithmeticInputError(ValueError):
    """The model's call cannot be answered; the message says why and what would work."""


# --- calculate ---------------------------------------------------------------------------------


def _exactly_two(op: str, values: Sequence[float], names: str) -> tuple[float, float]:
    if len(values) != 2:
        raise ArithmeticInputError(
            f"{op} takes exactly 2 values, {names}; got {len(values)}. "
            "For more than two numbers, chain calls or use sum or product."
        )
    return values[0], values[1]


def _difference(values: Sequence[float]) -> float:
    a, b = _exactly_two("difference", values, "[a, b], and returns a - b")
    return a - b


def _ratio(values: Sequence[float]) -> float:
    a, b = _exactly_two("ratio", values, "[a, b], and returns a / b")
    if b == 0:
        raise ArithmeticInputError("ratio cannot divide by zero: b (the second value) is 0.")
    return a / b


def _percent_of(values: Sequence[float]) -> float:
    part, whole = _exactly_two(
        "percent_of", values, "[part, whole], and returns 100 * part / whole"
    )
    if whole == 0:
        raise ArithmeticInputError("percent_of cannot divide by zero: whole (second value) is 0.")
    return 100 * part / whole


def _percent_change(values: Sequence[float]) -> float:
    old, new = _exactly_two(
        "percent_change", values, "[old, new], and returns 100 * (new - old) / old"
    )
    if old == 0:
        raise ArithmeticInputError("percent_change is undefined when old (the first value) is 0.")
    return 100 * (new - old) / old


def _discount(values: Sequence[float]) -> float:
    price, percent_off = _exactly_two(
        "discount", values, "[price, percent_off], and returns price * (1 - percent_off / 100)"
    )
    if not 0 <= percent_off <= 100:
        raise ArithmeticInputError(
            f"discount needs percent_off between 0 and 100; got {percent_off:g}."
        )
    return price * (1 - percent_off / 100)


_OPS: dict[str, Callable[[Sequence[float]], float]] = {
    "sum": lambda v: math.fsum(v),
    "difference": _difference,
    "product": lambda v: math.prod(v),
    "ratio": _ratio,
    "percent_of": _percent_of,
    "percent_change": _percent_change,
    "discount": _discount,
    "min": lambda v: min(v),
    "max": lambda v: max(v),
    "mean": lambda v: statistics.fmean(v),
    "median": lambda v: statistics.median(v),
}

CALCULATE_DESCRIPTION = (
    "Exact arithmetic on numbers. Use it for every number in your answer that is not copied "
    "from a record: never compute in your head. Give op and values. Ops: "
    "sum (1 or more values: their total); "
    "product (1 or more: their product); "
    "difference (exactly 2, [a, b]: a - b); "
    "ratio (exactly 2, [a, b]: a / b, b not 0); "
    "percent_of (exactly 2, [part, whole]: 100 * part / whole, so [6, 40] gives 15, meaning "
    "6 is 15% of 40); "
    "percent_change (exactly 2, [old, new]: 100 * (new - old) / old, old not 0); "
    "discount (exactly 2, [price, percent_off]: price * (1 - percent_off / 100), percent_off "
    "from 0 to 100); "
    "min, max, mean, median (1 or more values: as named). "
    "Give only numbers from this turn's tool results or the shopper's messages: the store checks "
    "a result against its inputs, and a result over any other number can't be stated. "
    "Returns the result unrounded; round it when you write it. A call that cannot be answered "
    "comes back as an error that says why."
)


def calculate(inp: CalculateInput) -> CalculateOutput:
    try:
        result = _OPS[inp.op](inp.values)
    except ArithmeticInputError:
        raise
    except (ArithmeticError, ValueError) as exc:
        raise ArithmeticInputError(f"{inp.op} could not be computed: {exc}.") from exc
    if not math.isfinite(result):
        raise ArithmeticInputError(
            f"{inp.op} gives a result that is not a finite number (too large or undefined)."
        )
    return CalculateOutput(op=inp.op, values=list(inp.values), result=result)


# --- convert_units -----------------------------------------------------------------------------

# Canonical unit -> size in the dimension's base unit (metres, grams, millilitres).
_LENGTH_M = {
    "mm": 0.001,
    "cm": 0.01,
    "m": 1.0,
    "km": 1000.0,
    "in": 0.0254,
    "ft": 0.3048,
    "yd": 0.9144,
    "mi": 1609.344,
}
_MASS_G = {"mg": 0.001, "g": 1.0, "kg": 1000.0, "oz": 28.349523125, "lb": 453.59237}
_VOLUME_ML = {
    "ml": 1.0,
    "l": 1000.0,
    "fl_oz": 29.5735295625,
    "cup": 236.5882365,
    "pint": 473.176473,
    "quart": 946.352946,
    "gallon": 3785.411784,
}
_TEMPERATURES = ("c", "f", "k")

_DIMENSIONS: dict[str, dict[str, float] | None] = {
    "length": _LENGTH_M,
    "mass": _MASS_G,
    "volume": _VOLUME_ML,
    "temperature": None,
}

_ALIASES: dict[str, tuple[str, ...]] = {
    "mm": ("millimeter", "millimeters", "millimetre", "millimetres"),
    "cm": ("centimeter", "centimeters", "centimetre", "centimetres"),
    "m": ("meter", "meters", "metre", "metres"),
    "km": ("kilometer", "kilometers", "kilometre", "kilometres"),
    "in": ("inch", "inches"),
    "ft": ("foot", "feet"),
    "yd": ("yard", "yards"),
    "mi": ("mile", "miles"),
    "mg": ("milligram", "milligrams"),
    "g": ("gram", "grams"),
    "kg": ("kilogram", "kilograms", "kilo", "kilos"),
    "oz": ("ounce", "ounces"),
    "lb": ("lbs", "pound", "pounds"),
    "ml": ("milliliter", "milliliters", "millilitre", "millilitres"),
    "l": ("liter", "liters", "litre", "litres"),
    "fl_oz": ("floz", "fluid_ounce", "fluid_ounces", "fl_ounce", "fl_ounces"),
    "cup": ("cups",),
    "pint": ("pints", "pt"),
    "quart": ("quarts", "qt"),
    "gallon": ("gallons", "gal"),
    "c": ("celsius", "degc", "deg_c"),
    "f": ("fahrenheit", "degf", "deg_f"),
    "k": ("kelvin", "degk", "deg_k"),
}

_CANONICAL: dict[str, str] = {}
for _dimension_units in (_LENGTH_M, _MASS_G, _VOLUME_ML, dict.fromkeys(_TEMPERATURES)):
    for _name in _dimension_units:
        _CANONICAL[_name] = _name
for _name, _names in _ALIASES.items():
    for _alias in _names:
        _CANONICAL[_alias] = _name

_DIMENSION_OF: dict[str, str] = {}
for _dimension, _table in _DIMENSIONS.items():
    for _name in _table if _table is not None else _TEMPERATURES:
        _DIMENSION_OF[_name] = _dimension

_SUPPORTED = (
    "length: mm, cm, m, km, in, ft, yd, mi; mass: mg, g, kg, oz, lb; "
    "volume (US customary): ml, l, fl_oz, cup, pint, quart, gallon; temperature: c, f, k"
)

CONVERT_UNITS_DESCRIPTION = (
    "Convert a number from one unit to another with exact factors. Use it for every unit "
    "conversion: never convert in your head. Give value, from_unit and to_unit. Units are not "
    "case-sensitive and common spellings work (inch, inches, in; fl oz, fl_oz; lbs). "
    f"Supported units: {_SUPPORTED}. Volumes are US customary: 1 gallon is 3.785411784 l, "
    "1 cup is 8 fl_oz. Both units must measure the same thing (length, mass, volume or "
    "temperature); mixing them, an unknown unit or a temperature below absolute zero comes back "
    "as an error. Returns the result unrounded; round it when you write it."
)


def _canonical(unit: str) -> str:
    key = unit.strip().lower().replace("°", "").replace(".", "").replace("-", " ")
    key = "_".join(key.split())
    if key not in _CANONICAL:
        raise ArithmeticInputError(f"Unknown unit {unit!r}. Supported units: {_SUPPORTED}.")
    return _CANONICAL[key]


def _to_kelvin(value: float, unit: str) -> float:
    if unit == "c":
        return value + 273.15
    if unit == "f":
        return (value - 32) * 5 / 9 + 273.15
    return value


def _from_kelvin(kelvin: float, unit: str) -> float:
    if unit == "c":
        return kelvin - 273.15
    if unit == "f":
        return (kelvin - 273.15) * 9 / 5 + 32
    return kelvin


def convert_units(inp: ConvertUnitsInput) -> ConvertUnitsOutput:
    src, dst = _canonical(inp.from_unit), _canonical(inp.to_unit)
    dimension = _DIMENSION_OF[src]
    if _DIMENSION_OF[dst] != dimension:
        raise ArithmeticInputError(
            f"Cannot convert {src} ({dimension}) to {dst} ({_DIMENSION_OF[dst]}): the units "
            f"must measure the same thing. Supported units: {_SUPPORTED}."
        )
    table = _DIMENSIONS[dimension]
    if table is None:
        kelvin = _to_kelvin(inp.value, src)
        if kelvin < -1e-9:
            raise ArithmeticInputError(
                f"{inp.value:g} {src} is below absolute zero (0 k = -273.15 c = -459.67 f)."
            )
        result = inp.value if src == dst else _from_kelvin(kelvin, dst)
    else:
        result = inp.value * table[src] / table[dst]
    if not math.isfinite(result):
        raise ArithmeticInputError("The converted value is not a finite number (too large).")
    return ConvertUnitsOutput(value=inp.value, from_unit=src, to_unit=dst, result=result)
