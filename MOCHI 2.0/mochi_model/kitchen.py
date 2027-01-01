"""Offline deterministic kitchen and metric conversions. No model or network.

Same-dimension unit factors are fixed; cross-dimension ingredient conversions
are approximate, using explicitly identified serving weights. No generic
millilitres-to-grams conversion is allowed.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, localcontext

D = Decimal
US_GAL = D("3785.411784")
IMP_GAL = D("4546.09")
US_DRY_GAL = D("4404.88377086")
US_CUP = US_GAL / 16
US_TBSP = US_CUP / 16
US_TSP = US_TBSP / 3
CNF = "https://food-nutrition.canada.ca/cnf-fce/serving-portion?id="
BAKING = "https://www.kingarthurbaking.com/learn/ingredient-weight-chart"
NIST = "NIST SI conversion factors"
UNIT = {}
AMBIG = {}


def add(label, dim, factor, aliases=()):
    entry = (label, dim, D(factor))
    for alias in (label, *aliases):
        UNIT[alias] = entry
    return entry


def variants(aliases, *entries):
    for alias in aliases:
        AMBIG[alias] = entries


add("ml", "volume", 1, ("milliliter", "milliliters", "millilitre", "millilitres", "cc", "cm3"))
add("l", "volume", 1000, ("liter", "liters", "litre", "litres"))
us_cup = add("us cup", "volume", US_CUP, ("us cups", "american cup", "american cups"))
metric_cup = add("metric cup", "volume", 250, ("metric cups", "canadian cup", "canadian cups"))
add("imperial cup", "volume", IMP_GAL / 16, ("imperial cups", "uk cup", "uk cups"))
us_tbsp = add("us tbsp", "volume", US_TBSP, ("us tablespoon", "us tablespoons"))
metric_tbsp = add("metric tbsp", "volume", 15, ("metric tablespoon", "metric tablespoons", "canadian tablespoon", "canadian tbsp"))
add("australian tbsp", "volume", 20, ("australian tablespoon", "australian tablespoons"))
us_tsp = add("us tsp", "volume", US_TSP, ("us teaspoon", "us teaspoons"))
metric_tsp = add("metric tsp", "volume", 5, ("metric teaspoon", "metric teaspoons", "canadian teaspoon", "canadian tsp"))
us_fl = add("us fl oz", "volume", US_GAL/128, ("us fluid ounce", "us fluid ounces"))
imp_fl = add("imperial fl oz", "volume", IMP_GAL/160, ("uk fl oz", "imperial fluid ounce", "imperial fluid ounces", "uk fluid ounce", "uk fluid ounces"))
us_pt = add("us pint", "volume", US_GAL/8, ("us pints", "us liquid pint"))
imp_pt = add("imperial pint", "volume", IMP_GAL/8, ("imperial pints", "uk pint", "uk pints"))
us_qt = add("us quart", "volume", US_GAL/4, ("us quarts", "us liquid quart"))
imp_qt = add("imperial quart", "volume", IMP_GAL/4, ("imperial quarts", "uk quart", "uk quarts"))
us_gal = add("us gallon", "volume", US_GAL, ("us gallons", "us gal"))
imp_gal = add("imperial gallon", "volume", IMP_GAL, ("imperial gallons", "imperial gal", "uk gallon", "uk gallons"))
add("us dry pint", "volume", US_DRY_GAL/8, ("us dry pints",))
add("us dry quart", "volume", US_DRY_GAL/4, ("us dry quarts",))
variants(("cup", "cups"), us_cup, metric_cup)
variants(("tbsp", "tbs", "tablespoon", "tablespoons"), us_tbsp, metric_tbsp)
variants(("tsp", "teaspoon", "teaspoons"), us_tsp, metric_tsp)
variants(("fl oz", "fluid ounce", "fluid ounces"), us_fl, imp_fl)
variants(("pint", "pints", "pt"), us_pt, imp_pt)
variants(("quart", "quarts", "qt"), us_qt, imp_qt)
variants(("gallon", "gallons", "gal"), us_gal, imp_gal)

add("g", "mass", 1, ("gram", "grams"))
add("kg", "mass", 1000, ("kilogram", "kilograms"))
add("mg", "mass", "0.001", ("milligram", "milligrams"))
add("oz", "mass", "28.349523125", ("ounce", "ounces", "weight ounce", "weight ounces"))
add("lb", "mass", "453.59237", ("lbs", "pound", "pounds"))
add("mm", "length", 1, ("millimeter", "millimetre", "millimeters", "millimetres"))
add("cm", "length", 10, ("centimeter", "centimetre", "centimeters", "centimetres"))
add("m", "length", 1000, ("meter", "metre", "meters", "metres"))
add("km", "length", 1000000, ("kilometer", "kilometre", "kilometers", "kilometres"))
add("inch", "length", "25.4", ("in", "inches"))
add("ft", "length", "304.8", ("foot", "feet"))
add("yd", "length", "914.4", ("yard", "yards"))
add("mi", "length", "1609344", ("mile", "miles"))
add("c", "temperature", 1, ("celsius", "°c", "degrees c", "degree c", "degrees celsius"))
add("f", "temperature", 1, ("fahrenheit", "°f", "degrees f", "degree f", "degrees fahrenheit"))

# Fixed elapsed durations only, not calendar arithmetic or time zones.
add("s", "duration", 1, ("sec", "secs", "second", "seconds"))
add("min", "duration", 60, ("mins", "minute", "minutes"))
add("h", "duration", 3600, ("hr", "hrs", "hour", "hours"))
add("day", "duration", 86400, ("days", "24-hour day", "24-hour days"))
add("week", "duration", 604800, ("weeks", "wk", "wks"))

# (ingredient, grams, millilitres, source spec). All are average portions,
# not exact material densities. "Flour" means the named all-purpose form;
# "rice" alone is deliberately ambiguous since dry and cooked differ.
FOODS = {}
def food(name, grams, ml, code, aliases=()):
    entry = (name, D(grams), D(ml), (code if isinstance(code, str) and code.startswith("https://") else CNF + str(code)) if code else "Approximation for water near room temperature")
    for key in (name, *aliases):
        FOODS[key] = entry

food("all-purpose unbleached flour", "132.1", 250, 6642, ("flour", "all purpose flour", "all-purpose flour", "white flour"))
food("whole-wheat flour", "126.8", 250, 4500, ("whole wheat flour",))
food("granulated sugar", "211.3", 250, 4318, ("sugar", "white sugar"))
food("unsifted icing sugar", "126.8", 250, 4319, ("powdered sugar", "icing sugar", "confectioners sugar"))
food("sifted icing sugar", "105.7", 250, 4319)
food("table salt", "6.1", 5, 214, ("salt",))
food("dry white long-grain rice", "195.5", 250, 4471, ("uncooked rice", "dry rice", "dry white rice"))
food("cooked white long-grain rice", "166.9", 250, 4523, ("cooked rice",))
food("regular butter", "239.9", 250, 118, ("butter", "salted butter"))
food("whole milk", "103.1", 100, 113, ("milk",))
food("skim milk", "103.6", 100, 114)
food("olive oil", "13.7", 15, 422)
food("soybean oil", "92.1", 100, 419)
food("honey", "21.5", 15, 4294)
food("unsweetened cocoa powder", "90.9", 250, 4223, ("cocoa powder",))
food("natural peanut butter", "15.7", 15, 6289, ("peanut butter",))
food("water", 1, 1, None)
food("cornstarch", "135.2", 250, 4419, ("corn starch",))
food("active dry yeast", "4.1", 5, 4008)
food("baking powder", 4, US_TSP, BAKING)
food("baking soda", 3, US_TSP / 2, BAKING, ("bicarbonate of soda",))
food("instant yeast", 7, US_TSP * D("2.25"), BAKING)
food("packed brown sugar", 213, US_CUP, BAKING, ("brown sugar packed",))
food("maple syrup", 156, US_CUP/2, BAKING)

FRACTIONS = {"¼": "1/4", "½": "1/2", "¾": "3/4", "⅓": "1/3", "⅔": "2/3",
             "⅛": "1/8", "⅜": "3/8", "⅝": "5/8", "⅞": "7/8"}
QTY = re.compile(r"^([+-]?(?:\d{1,9}\s+\d{1,8}/\d{1,8}|\d{1,9}/\d{1,8}|\d{1,9}(?:\.\d{1,8})?|\.\d{1,8}))\s*(.+)$")


def _plain(s):
    for char, fraction in FRACTIONS.items():
        s = s.replace(char, " " + fraction + " ")
    s = s.casefold().replace("u.s.", "us").replace("u.k.", "uk").replace("fl. oz.", "fl oz").replace("fl. oz", "fl oz")
    return " ".join(s.strip().rstrip("?!.").split())


def _number(text):
    sign = -1 if text.startswith("-") else 1
    value = text.lstrip("+-")
    try:
        if "/" in value:
            parts = value.split()
            num, den = parts[-1].split("/")
            result = (D(parts[0]) if len(parts) == 2 else D(0)) + D(num) / D(den)
        else:
            result = D(value)
        if not result.is_finite() or result > D("1000000000"):
            raise ValueError("Quantity is outside the supported range.")
        return result * sign
    except (InvalidOperation, ArithmeticError, ValueError) as exc:
        raise ValueError("Enter a finite quantity with a nonzero fraction denominator.") from exc


def _unit(text):
    text = text.strip()
    for key in sorted(set(UNIT) | set(AMBIG), key=len, reverse=True):
        if text == key or text.startswith(key + " "):
            rest = text[len(key):].strip()
            if rest.startswith("of "):
                rest = rest[3:].strip()
            return AMBIG.get(key) or (UNIT[key],), rest
    raise ValueError("Unrecognized unit. Try ml, g, kg, oz, lb, US cup, metric cup, imperial fl oz, °C or °F.")


def _display(x, *, approximate=False):
    # Keep small nonzero values visible without misleading precision.
    scale = D("0.1") if approximate and abs(x) >= 1 else (D("0.001") if abs(x) >= D("0.01") else D("0.000001"))
    rounded = x.quantize(scale)
    if x and not rounded:
        return f"{x:.5E}"
    return format(rounded, "f").rstrip("0").rstrip(".") if "." in format(rounded, "f") else str(rounded)


def convert(text):
    if not isinstance(text, str) or len(text) > 200:
        raise ValueError("Enter one bounded conversion.")
    source, sep, target = _plain(text).partition(" to ")
    if not sep:
        source, sep, target = _plain(text).rpartition(" in ")
    if not sep:
        raise ValueError("Use Convert: 2 US cups to ml or Convert: 250 ml flour to g.")
    match = QTY.fullmatch(source)
    if not match:
        raise ValueError("Enter one number, unit and optional ingredient.")
    amount = _number(match[1])
    sources, left_food = _unit(match[2])
    targets, right_food = _unit(target)
    if left_food and right_food and left_food != right_food:
        raise ValueError("Specify only one matching ingredient.")
    ingredient = left_food or right_food
    if len(sources) > 1 and len(targets) > 1:
        raise ValueError("Specify the regional unit on at least one side (US, metric/Canadian or imperial).")
    output = []
    with localcontext() as ctx:
        ctx.prec = 32
        for src in sources:
            for dst in targets:
                a, dim1, f1 = src
                b, dim2, f2 = dst
                note = NIST
                approximate = False
                if "duration" in (dim1, dim2):
                    if dim1 != dim2 or ingredient:
                        raise ValueError("Elapsed duration cannot be converted to another dimension or combined with an ingredient.")
                    if amount < 0:
                        raise ValueError("Elapsed duration must be nonnegative.")
                    result = amount * f1 / f2
                    note = "Fixed elapsed duration; a day here is 24 hours, not a calendar-date calculation"
                elif "temperature" in (dim1, dim2):
                    if dim1 != dim2 or ingredient:
                        raise ValueError("Temperature cannot be converted to mass, volume or length.")
                    result = amount if a == b else ((amount - 32) * 5 / 9 if a == "f" else amount * 9 / 5 + 32)
                else:
                    if amount < 0:
                        raise ValueError("Kitchen quantities and distances must be nonnegative.")
                    if dim1 == dim2:
                        result = amount * f1 / f2
                        if dim1 == "volume":
                            note += "; volume is the same unit for dry and wet ingredients"
                    elif {dim1, dim2} == {"mass", "volume"}:
                        if ingredient not in FOODS:
                            raise ValueError("Volume and mass are different. Specify a supported ingredient, for example 250 ml flour to g, or 100 g honey to ml. I won't guess an unknown density.")
                        food_name, grams, ml, citation = FOODS[ingredient]
                        result = amount * f1 * grams / ml / f2 if dim1 == "volume" else amount * f1 * ml / grams / f2
                        note = f"{food_name}; approximate {grams} g per {ml} ml ({citation}). Packing, brand and temperature may affect weight. Use a scale for precision."
                        approximate = True
                    else:
                        raise ValueError("These units measure different quantities and cannot be converted directly.")
                output.append(f"{_display(amount)} {a} {'≈' if approximate else '='} {_display(result, approximate=approximate)} {b} [{note}]")
    return "Offline conversion (rounded display):\n" + "\n".join(output)


HELP = ("Offline kitchen converter. Try Convert: 1 US cup to ml; Convert: 250 ml flour to g; "
        "Convert: 100 g honey to ml; Convert: 350 F to C. Metric/Canadian cups are 250 ml; US cups about 236.6 ml. "
        "Unqualified cups/spoons/fluid ounces show regional alternatives. Ounces by weight differ from fluid ounces. "
        "Mass-to-volume conversion requires an ingredient. Type Ingredients for the supported list.")


def handle(prompt):
    if not isinstance(prompt, str):
        return None
    p = prompt.strip()
    if p.casefold() in {"convert", "conversion", "conversions", "kitchen converter"}:
        return HELP
    if p.casefold() in {"ingredients", "conversion ingredients"}:
        return "Supported reference ingredients (approximate portions): " + ", ".join(sorted({x[0] for x in FOODS.values()}))
    found = re.fullmatch(r"convert(?:\s*:\s*|\s+)(.+)", p, re.I)
    if found:
        # The HTML panel consults the converter before ordinary chat. A
        # uniquely scoped text-format demand is not a numerical conversion;
        # defer it to the existing guarded text-transform route. Never infer
        # formatting from the generic word "convert" alone.
        from . import text_tasks
        if text_tasks.demand(p) is not None:
            return None
    expression = found[1] if found else None
    if expression is None:
        # Natural unit questions are another meaning-to-logic route. Recognize
        # only complete, known unit names; never infer an ingredient or density.
        question = re.fullmatch(r"how many (.+?) (?:are |is )?in (.+)", _plain(p))
        if question and (question[1] in UNIT or question[1] in AMBIG):
            source = re.sub(r"^(?:a|an|one) ", "1 ", question[2])
            match = QTY.fullmatch(source)
            if match and (match[2] in UNIT or match[2] in AMBIG):
                if any(UNIT.get(unit, ("", "", None))[1] == "temperature"
                       for unit in (question[1], match[2])):
                    return "Temperature values and temperature differences are not the same. Use Convert: for an explicit temperature value."
                expression = source + " to " + question[1]
        if expression is None:
            return None
    try:
        return convert(expression)
    except (ValueError, ArithmeticError) as exc:
        return str(exc)


_CULINARY = {"rice", "bread", "pizza", "milk", "mayonnaise", "mayo", "stew",
             "soup", "pasta", "cake", "cookies", "pancakes", "sauce", "gravy",
             "dough", "porridge", "oatmeal", "salad", "meatballs", "chicken",
             "beef", "pork", "fish", "eggs", "lentils", "beans", "pudding",
             "pie", "tart", "muffins", "casserole", "dessert", "sandwich"}


def recipe_subject(prompt):
    """Identify short culinary requests; never invent a recipe from a word."""
    if not isinstance(prompt, str) or len(prompt) > 150:
        return None
    q = " ".join(prompt.casefold().strip().rstrip(".?!").split())
    q = re.sub(r"^(?:mochi,? |please )+", "", q)
    explicit = re.fullmatch(
        r"(?:(?:give me|can you give me|show me|i need|i want) (?:a )?)?recipe (?:(?:for|of) )?(.+)", q)
    trailing = re.fullmatch(r"(.+?) recipe", q)
    cooking = re.fullmatch(r"(?:(?:how (?:do i |can i |should i |to )?|can you |could you |please ))?"
                           r"(?:cook|bake|roast|boil|fry|steam) (.+)", q)
    making = re.fullmatch(r"(?:how (?:do i |can i |to )|can you |could you )make (.+)", q)
    match = explicit or trailing or cooking
    if not match and making:
        words = set(re.findall(r"[a-z]+", making[1]))
        if words & _CULINARY or making[1] in FOODS:
            match = making
    if not match:
        return None
    dish = re.sub(r"^(?:a|an|the) ", "", match[1]).strip()
    dish = re.sub(r" from scratch$", "", dish)
    return dish if re.fullmatch(r"[a-z][a-z0-9 -]{0,69}", dish) else None
