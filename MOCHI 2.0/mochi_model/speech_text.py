"""Bounded, speech-only normalization shared by the two offline voices.

Only specific numeric-unit and AM/PM clock patterns are rewritten. The chat
text, user records and measurement arithmetic are never modified.
"""
from __future__ import annotations

import re


_UNITS = {
    "mL": "milliliter", "ml": "milliliter", "L": "liter",
    "kg": "kilogram", "mg": "milligram", "g": "gram",
    "cm": "centimeter", "mm": "millimeter", "km": "kilometer",
    "lb": "pound", "lbs": "pound", "oz": "ounce", "fl oz": "fluid ounce",
    "tsp": "teaspoon", "tbsp": "tablespoon",
    "°C": "degree Celsius", "°F": "degree Fahrenheit",
}
# Restrict to unambiguous symbols with a numeric quantity; in/ft and tiny
# quantities inside identifiers or malformed thousands are not guessed.
_VULGAR = {"½": (1, 2), "¼": (1, 4), "¾": (3, 4), "⅓": (1, 3), "⅔": (2, 3),
           "⅛": (1, 8), "⅜": (3, 8), "⅝": (5, 8), "⅞": (7, 8)}
_QUANTITY = (
    r"[-+−]?(?:(?:[0-9]+[ \t]+)?[0-9]+[/⁄][0-9]+|[0-9]*[" +
    "".join(_VULGAR) + r"]|(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?)"
)
_UNIT = re.compile(
    r"(?<![\w.,/⁄])(" + _QUANTITY + r")\s*(" +
    "|".join(re.escape(unit) for unit in sorted(_UNITS, key=len, reverse=True)) + r")\b"
)
_CLOCK = re.compile(r"(?<![\w.:])(?:0?([1-9])|(1[0-2])):([0-5][0-9])\s*([AP])\.?M\b", re.IGNORECASE)


def _spoken_quantity(quantity: str) -> tuple[str, bool] | None:
    """Return spoken quantity and singular-unit flag, or none if invalid."""
    quantity = quantity.replace("−", "-")
    negative = quantity.startswith("-")
    unsigned = quantity.lstrip("+-")
    if unsigned[-1] in _VULGAR:
        num, denom = _VULGAR[unsigned[-1]]
        whole = int(unsigned[:-1] or "0")
    elif "/" in unsigned or "⁄" in unsigned:
        mixed = unsigned.replace("⁄", "/").split()
        num, denom = map(int, mixed[-1].split("/"))
        whole = int(mixed[0]) if len(mixed) == 2 else 0
    else:
        integral, _, decimal = unsigned.replace(",", "").partition(".")
        return quantity, integral.lstrip("0") == "1" and not decimal.strip("0")
    if denom == 0:
        return None
    # Common cooking fractions use natural denominator words. For everything
    # else say the exact ratio, rather than rounding an amount.
    names = {2: ("half", "halves"), 3: ("third", "thirds"), 4: ("quarter", "quarters"),
             5: ("fifth", "fifths"), 6: ("sixth", "sixths"), 7: ("seventh", "sevenths"),
             8: ("eighth", "eighths"), 9: ("ninth", "ninths"), 10: ("tenth", "tenths")}
    part = f"{num} {names[denom][int(num != 1)]}" if denom in names else f"{num} over {denom}"
    prefix = "minus " if negative else "plus " if quantity.startswith("+") else ""
    if not whole and 0 < num <= denom:
        return prefix + part + " of a", True
    return prefix + (f"{whole} and " if whole else "") + part, whole * denom + num <= denom


def normalize_measurements(text: str) -> str:
    """Expand measurements and explicit 12-hour times; preserve punctuation."""
    def unit(match):
        quantity, symbol = match.groups()
        result = _spoken_quantity(quantity)
        if result is None:
            return match.group()
        spoken, singular = result
        name = _UNITS[symbol]
        if not singular:
            name = (name.replace("degree ", "degrees ", 1)
                    if name.startswith("degree ") else name + "s")
        return spoken + " " + name

    def clock(match):
        first, second, minutes, period = match.groups()
        hour = first or second
        # Keep the "oh" in times such as 4:05 PM without vocalizing leading
        # zeros in the hour. Insert no artificial sentence stop.
        spoken = "o'clock" if minutes == "00" else "oh " + minutes[1] if minutes.startswith("0") else minutes
        suffix = "ay em" if period.upper() == "A" else "pee em"
        return f"{hour} {spoken} {suffix}"

    return _CLOCK.sub(clock, _UNIT.sub(unit, text))


def plain_speech(text: str) -> str:
    """Remove common Markdown markers and link URLs from spoken output only."""
    # Speak the label of a Markdown link, not its URL or punctuation.
    text = re.sub(r"\[([^\]\n]+)\]\(https?://[^()\s]+\)", r"\1", text, flags=re.IGNORECASE)
    # Preserve terminal sentence punctuation after a bare URL.
    def link(match):
        url = match.group()
        tail = url[len(url.rstrip(".,!?;:")):]
        return "link" + tail
    text = re.sub(r"https?://\S+", link, text, flags=re.IGNORECASE)
    # Structural Markdown markers rather than arbitrary punctuation that
    # may form part of a calculation (multiplication, negative signs).
    text = re.sub(r"(?m)^[ \t]{0,3}(?:#{1,6}[ \t]+|[-*+][ \t]+(?=[A-Za-z]))", "", text)
    text = re.sub(r"(\*\*|__|\x60)([^\n]+?)\1", r"\2", text)
    return text
