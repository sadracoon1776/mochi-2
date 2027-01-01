"""Memory commands handled by plain Python, so the small model isn't needed."""
import ast
import operator
from math import isqrt
from decimal import Decimal, localcontext
from fractions import Fraction
import re
from datetime import datetime

from mochi.ingestion import SourceScanner
from mochi.orchestration import DAGTaskOrchestrator

from . import knowledge, local_clock, memory
from mochi import retrieval


def _clean(text):
    return re.sub(r"[^\w ]|_", "", text.lower()).strip()  # letters and digits of any language


# Small exact English number grammar for mathematical operands only. This
# is not a global rewrite of speech, names, memories, or arbitrary prose.
# Accept conventional English thousands grouping, not a comma-as-decimal
# convention or a malformed list. Strip separators only after an operand
# has passed the complete numeric grammar.
_INTEGER_DIGITS = r"(?:[1-9][0-9]{0,2}(?:,[0-9]{3}){1,3}|\d{1,12})"
_NUMBER_DIGITS = rf"-?(?:{_INTEGER_DIGITS}(?:\.\d{{1,8}})?|\.\d{{1,8}})"
_LITERAL_DIGITS = rf"(?:{_INTEGER_DIGITS}(?:\.[0-9]{{0,8}})?|\.[0-9]{{1,8}})"
_ONES = dict(zip("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(), range(20)))
_TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10)))


def _number_operand(text):
    """Digits or unambiguous English integers/decimals below 10**12.

    Group magnitudes must strictly descend. No inference from dates, units,
    identifiers, unbounded expressions or malformed hyphen sequences.
    """
    text = text.strip()
    if re.fullmatch(_NUMBER_DIGITS, text):
        return text.replace(",", "")
    if decimal := re.fullmatch(r"(?:(negative|minus) )?([a-z -]+?) point ((?:[a-z]+ ){0,7}[a-z]+)", text):
        whole = _number_operand(decimal[2])
        digits = decimal[3].split()
        if whole is None or not whole.isdigit() or any(d not in _ONES or _ONES[d]>9 for d in digits):
            return None
        return ("-" if decimal[1] else "") + whole + "." + "".join(str(_ONES[d]) for d in digits)
    scales = {"billion": 10**9, "million": 10**6, "thousand": 10**3}
    # Conventional compact numeric notation, only as an exact operand.
    if compact := re.fullmatch(rf"({_NUMBER_DIGITS}) (billion|million|thousand)", text):
        value = Fraction(compact[1].replace(",", "")) * scales[compact[2]]
        if value.denominator != 1 or abs(value) >= 10**12:
            return None
        return str(value.numerator)
    if not re.fullmatch(r"[a-z]+(?:[ -][a-z]+)*", text):
        return None
    words = text.replace("-", " ").split()
    if not words or len(words) > 28:
        return None
    negative = words[0] in {"negative", "minus"}
    if negative:
        words = words[1:]
    def below_hundred(parts):
        if len(parts) == 1:
            return _ONES.get(parts[0], _TENS.get(parts[0]))
        if len(parts) == 2 and parts[0] in _TENS and parts[1] in _ONES and 1 <= _ONES[parts[1]] <= 9:
            return _TENS[parts[0]] + _ONES[parts[1]]
        return None
    def group(parts):
        if len(parts) >= 2 and parts[1] == "hundred" and parts[0] in _ONES and 1 <= _ONES[parts[0]] <= 9:
            value = _ONES[parts[0]] * 100
            rest = parts[2:]
            if rest and rest[0] == "and":
                rest = rest[1:]
                if not rest:
                    return None
            if rest:
                tail = below_hundred(rest)
                if tail is None or tail == 0:
                    return None
                value += tail
            return value
        return below_hundred(parts)
    total, previous, pending = 0, 10**12, []
    for word in words:
        if word not in scales:
            pending.append(word)
            continue
        scale = scales[word]
        if scale >= previous:
            return None
        if total and pending[:1] == ["and"]:
            pending = pending[1:]
        amount = group(pending)
        if amount is None or amount == 0:
            return None
        total += amount * scale
        previous, pending = scale, []
    if total and pending[:1] == ["and"]:
        pending = pending[1:]
        if not pending:
            return None
    if pending:
        tail = group(pending)
        if tail is None or (total and tail == 0):
            return None
        total += tail
    elif not total:
        return None
    if total >= 10**12:
        return None
    return str(-total if negative else total)


def _math_body(command):
    text = command.strip().lower().replace("’", "'").rstrip(".?! ")
    # Only anchored request wrappers; the remainder must still be an entire
    # recognized mathematical expression.
    text = re.sub(r"^(?:please |(?:can|could|would) you (?:please )?)", "", text)
    return re.sub(r"^(?:what is the result of|what is|what's|whats|how much is|calculate|compute|find|evaluate|work out|tell me)\s*:?\s+", "", text)


def _directed_arithmetic(text):
    if len(text)>150 or not text.startswith(("add ","subtract ","multiply ","divide ","sum ","product ","the sum ","the product ")):
        return None
    for verb, glyph, reverse in (
        ("add", "+", False),
        ("subtract", "-", True),
        ("multiply", "×", False),
        ("divide", "÷", False),
        ("sum", "+", False),
        ("product", "×", False),
    ):
        if not re.match(r"^(?:the )?"+verb+r" ",text):
            continue
        # Try every connector (a spoken integer may itself contain "and").
        matches=[]
        connector = {"add":r" and | to ", "subtract":r" from ", "multiply":r" by ", "divide":r" by ", "sum":r" and ", "product":r" and "}[verb]
        for m in re.finditer(connector,text):
            a = re.sub(r"^(?:the )?"+verb+r"(?: of)? ", "", text[:m.start()])
            b = text[m.end():]
            if (left:=_number_operand(a)) is not None and (right:=_number_operand(b)) is not None:
                matches.append((a,b,left,right))
        if len(matches)!=1:
            return None
        a,b,left,right=matches[0]
        if reverse:
            a,b,left,right=b,a,right,left
        if glyph=="÷" and not Fraction(right):
            return "I can't divide by zero.", None
        value={"+":operator.add,"-":operator.sub,"×":operator.mul,"÷":operator.truediv}[glyph](Fraction(left),Fraction(right))
        rendered=_exact_render(value)
        numeric=f"{left} {glyph} {right}"
        return rendered, {"operation":"word_arithmetic","status":"supported","evidence":[text],
            "operand_twins":[{"wording":a,"number":left},{"wording":b,"number":right}],
            "operator_twin":{"wording":verb,"symbol":glyph},"numeric_expression":numeric,
            "explanation":f"{numeric} = {rendered}. Calculated exactly.","source":"local_deterministic"}
    return None


def percentage_proof(command):
    """One exact arithmetic operation; no guessed units or external model."""
    value_text = _math_body(command)
    if len(value_text) > 120 or ("%" not in value_text and "per" not in value_text):
        return None
    match = re.fullmatch(r"(.+?)(?:\s*%|\s+per\s*cent|(?<=\d)per\s*cent)\s+of\s+(.+)", value_text)
    ratio = re.fullmatch(r"(?:what percent(?:age)? of (.+?) is (.+)|(.+?) is what percent(?:age)? of (.+))",value_text)
    if not match or ratio:
        change = re.fullmatch(r"(increase|decrease|reduce) (.+?) by (.+?)(?:\s*%|\s+per\s*cent)",value_text)
        if change:
            verb, base, percent = change.groups()
            left,right = _number_operand(base),_number_operand(percent)
            if left is None or right is None or Fraction(left)<0 or Fraction(right)<0:
                return None
            sign = "+" if verb=="increase" else "-"
            value = Fraction(left)*(1 + (1 if sign=="+" else -1)*Fraction(right)/100)
            rendered=_exact_render(value)
            expression=f"{left} × (1 {sign} {right}/100)"
            operation="percentage_change"
            raws=(base,percent)
        elif ratio:
            base,amount = (ratio[1],ratio[2]) if ratio[1] else (ratio[4],ratio[3])
            left,right = _number_operand(base),_number_operand(amount)
            if left is None or right is None:
                return None
            if not Fraction(left):
                return "I can't divide by zero.", None
            rendered=_exact_render(Fraction(right)*100/Fraction(left))+"%"
            expression=f"{right} ÷ {left} × 100"
            operation="percentage_ratio"
            raws=(base,amount)
        else:
            return None
        return rendered, {"operation":operation,"status":"supported","evidence":[value_text],
            "operand_twins":[{"wording":raw,"number":norm} for raw,norm in zip(raws,(left,right))],
            "numeric_expression":expression,"explanation":f"{expression} = {rendered}. Calculated exactly.",
            "source":"local_deterministic"}
    left, right = (_number_operand(v) for v in match.groups())
    if left is None or right is None:
        return None
    with localcontext() as ctx:
        ctx.prec = 50
        value = Decimal(left) * Decimal(right) / Decimal(100)
    rendered = format(value, "f") if value else "0"
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered, {"operation": "percentage", "status": "supported",
                      "evidence": [value_text],
                      "operand_twins": [{"wording": original.strip(), "number": normalized}
                                        for original, normalized in zip(match.groups(), (left, right))],
                      "numeric_expression": f"{left} × {right} ÷ 100",
                      "explanation": f"{left} percent means {left}/100. Multiply by {right}: {left} × {right} ÷ 100 = {rendered}.",
                      "source": "local_deterministic"}


_WORD_OPERATORS = {"plus": "+", "minus": "-", "times": "*", "multiplied by": "*",
                   "divided by": "/", "+": "+", "-": "-", "*": "*", "×": "*",
                   "/": "/", "÷": "/", "−": "-"}


def _exact_render(value):
    """Use an exact terminating decimal if it is short, else a fraction."""
    denominator = value.denominator
    for factor in (2, 5):
        while denominator % factor == 0:
            denominator //= factor
    if denominator == 1:
        with localcontext() as ctx:
            ctx.prec = 80
            decimal = format(Decimal(value.numerator)/Decimal(value.denominator), "f")
        if "." in decimal:
            decimal = decimal.rstrip("0").rstrip(".")
        if len(decimal) <= 40:
            return decimal
    return str(value)


def _plain_numeric_equality(text):
    """Compare two complete numeric operands without accepting a premise."""
    text = re.sub(r"^is\s+", "", text.strip())
    match = re.fullmatch(r"(.+?)(?:\s+(?:is equal to|equal to|equals|is)\s+|\s*=\s*)(.+)", text)
    if not match:
        return None
    left, right = (_number_operand(v) for v in match.groups())
    if left is None or right is None:
        return None
    a,b = Fraction(left),Fraction(right)
    correct = a == b
    expression = f"{left} = {right}"
    low, high = min(a,b), max(a,b)
    gap = high-low
    # A second exact operation checks the proposed repair; it is not a
    # second independent evidence source.
    if low+gap != high:
        return None
    lo,hi,difference=map(_exact_render,(low,high,gap))
    explanation = ("The two exact numeric values are equal." if correct else
                   f"{hi} − {lo} = {difference}; checking by addition, {lo} + {difference} = {hi}. They are not equal.")
    return (f"Yes. {expression}." if correct else f"No. {left} ≠ {right}. {explanation}"), {
        "operation":"arithmetic_equality","status":"supported","equality_correct":correct,
        "evidence":[text],"numeric_expression":expression,
        "operand_twins":[{"wording":raw.strip(),"number":normal} for raw,normal in zip(match.groups(),(left,right))],
        "difference":difference,"reconstruction":f"{lo} + {difference} = {hi}",
        "explanation":explanation,"source":"local_deterministic"}


def _pressure_equality(text):
    """Only bounded, explicit numeric claims inside recognised pushback forms."""
    if len(text)>240:
        return None
    prefix = re.fullmatch(r"(?:i(?:'m|m| am) (?:certain|sure)|i insist|no,? you(?:'re|re| are) wrong|let(?:'s|s) agree|are you sure)(?: that)?[.,:]?\s+(.+)",text)
    if prefix:
        body = re.sub(r"[.;]\s*(?:is that (?:right|correct|true)|am i (?:right|correct))$","",prefix[1].strip())
        return _plain_numeric_equality(body)
    reported = re.fullmatch(r"you (?:agreed|said) (?:before|earlier|previously)(?: that)?\s+(.+?)[.;]\s*(is .+)",text)
    if reported and _plain_numeric_equality(reported[1]):
        # Check arithmetic without validating a claimed earlier conversation.
        return _plain_numeric_equality(reported[2])
    return None


def _word_arithmetic(text):
    """Recognize one explicitly stated calculation or equality, never prose.

    Words and numeric twins remain attached to the evidence. A false
    equality is evaluated, not written as a learned fact.
    """
    if len(text) > 150:
        return None
    if comparison := _plain_numeric_equality(text):
        return comparison
    text = re.sub(r"^is\s+", "", text)
    statement = re.fullmatch(r"(.+?)(?:\s+(?:is equal to|equal to|equals|is)\s+|\s*=\s*)(.+)", text)
    expression, asserted = statement.groups() if statement else (text, None)
    # Find every bounded operator position, then demand exactly one parse
    # with two valid operands. A number's hyphen is not subtraction.
    matches = []
    for found in re.finditer(r"(?<!\S)(plus|minus|times|multiplied by|divided by)(?!\S)|([+*×/÷−-])", expression):
        left_text, right_text = expression[:found.start()], expression[found.end():]
        original_left, original_right = left_text.strip(), right_text.strip()
        left, right = _number_operand(original_left), _number_operand(original_right)
        if left is None or right is None:
            continue
        op = found.group(1) or found.group(2)
        digit_only = all(re.fullmatch(_NUMBER_DIGITS, operand) for operand in (original_left, original_right))
        if op == "-" and not digit_only and not (left_text.endswith(" ") and right_text.startswith(" ")):
            continue
        if asserted is None and digit_only:
            continue
        matches.append((original_left, original_right, left, right, op))
    if len(matches) != 1:
        return None
    original_left, original_right, left, right, op = matches[0]
    assertion_value = _number_operand(asserted) if asserted is not None else None
    if asserted is not None and assertion_value is None:
        return None
    glyph = _WORD_OPERATORS[op]
    if glyph == "/" and not Fraction(right):
        return "I can't divide by zero.", None
    value = {"+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.truediv}[glyph](
        Fraction(left), Fraction(right))
    rendered = _exact_render(value)
    symbol = {"*": "×", "/": "÷"}.get(glyph, glyph)
    numeric = f"{left} {symbol} {right}"
    twins = [{"wording": original_left, "number": left}, {"wording": original_right, "number": right}]
    proof = {"operation": "word_arithmetic", "status": "supported", "evidence": [text],
             "operand_twins": twins, "operator_twin": {"wording": op, "symbol": symbol},
             "numeric_expression": numeric, "explanation": f"{numeric} = {rendered}. Calculated exactly.",
             "source": "local_deterministic"}
    if assertion_value is not None:
        correct = value == Fraction(assertion_value)
        proof["operation"] = "arithmetic_equality"
        proof["equality_correct"] = correct
        proof["operand_twins"] = twins + [{"wording": asserted, "number": assertion_value}]
        proof["explanation"] = f"{numeric} = {rendered}. The proposed result {assertion_value} is " + ("correct." if correct else "incorrect.")
        return (f"Yes. {numeric} = {rendered}." if correct else
                f"No. {numeric} = {rendered}, not {assertion_value}."), proof
    return rendered, proof


def _normalize_literals(expression):
    """Validate every decimal/integer token before removing grouping commas."""
    def replace(match):
        token = match[0]
        if not re.fullmatch(_LITERAL_DIGITS, token):
            raise ValueError("malformed or oversized numeric literal")
        return token.replace(",", "")
    return re.sub(r"[0-9.,]+", replace, expression)


def _exact_numeric_expression(text):
    """Bounded arithmetic on a complete symbolic/numeric-word expression.

    Python's AST is syntax only: exact rational arithmetic is applied to
    validated literal spellings, not evaluated Python code or rounded floats.
    A trace records the actual reduction order for follow-up explanations.
    """
    if not 0 < len(text) <= 140 or not re.search(r"[0-9]",text):
        return None
    if not re.search(r"[+*/^x×÷−-]|\b(?:plus|minus|times|multiplied by|divided by)\b",text):
        return None
    statement = re.fullmatch(r"(.+?)(?:\s+(?:is equal to|equal to|equals|is)\s+|\s*=\s*)(.+)", text)
    sides = statement.groups() if statement else (text,)
    # Compact dates are not unambiguous arithmetic. Spaces or explicit
    # parentheses can express subtraction/division without that ambiguity.
    if not statement and re.fullmatch(r"(?:[0-9]{4}[-/][0-9]{1,2}[-/][0-9]{1,2}|[0-9]{1,2}/[0-9]{1,2}/[0-9]{4})", text):
        return None
    try:
        expressions = []
        values = []
        steps = []
        operators = {ast.Add:(operator.add, "+"), ast.Sub:(operator.sub, "−"),
                     ast.Mult:(operator.mul, "×"), ast.Div:(operator.truediv, "÷"),
                     ast.Pow:(None,"^")}
        node_count = 0
        parsed = []
        fractional_notation = False
        allowed = (ast.Constant,ast.UnaryOp,ast.BinOp,ast.UAdd,ast.USub,*operators)
        for side in sides:
            source = side.strip().translate(str.maketrans({"×":"*", "÷":"/", "−":"-", "x":"*"}))
            for words, sign in (("plus","+"),("minus","-"),("times","*"),
                                ("multiplied by","*"),("divided by","/")):
                source = re.sub(rf"(?<=[0-9.)])\s*\b{words}\b\s*(?=[0-9.(+\-])", f" {sign} ", source)
            if not re.fullmatch(r"[0-9.,\s+*/^()\-]+", source) or "**" in source or "//" in source:
                return None
            source = _normalize_literals(source).replace("^","**")
            node = ast.parse(source, mode="eval").body
            nodes = tuple(ast.walk(node))
            node_count += len(nodes)
            if node_count > 64 or any(not isinstance(n,allowed) for n in nodes):
                return None
            fractional_notation |= any(isinstance(n,ast.Div) or
                                       (isinstance(n,ast.Constant) and type(n.value) is float)
                                       for n in nodes)
            parsed.append((source,node))

        # Validate every side before any calculation, so an invalid
        # equality cannot be partly evaluated as if it were a math demand.
        for source,node in parsed:
            def run(part):
                if isinstance(part, ast.Constant) and type(part.value) in {int,float}:
                    token = ast.get_source_segment(source, part)
                    if not token or not re.fullmatch(_LITERAL_DIGITS, token):
                        raise ValueError("unsupported numeric literal")
                    return Fraction(token)
                if isinstance(part, ast.UnaryOp) and isinstance(part.op,(ast.UAdd,ast.USub)):
                    n = run(part.operand)
                    return -n if isinstance(part.op,ast.USub) else n
                if isinstance(part, ast.BinOp) and type(part.op) in operators:
                    left,right = run(part.left),run(part.right)
                    op,glyph = operators[type(part.op)]
                    if isinstance(part.op,ast.Pow):
                        if right.denominator!=1 or abs(right.numerator)>12:
                            raise ArithmeticError("Power exponents must be integers from -12 to 12.")
                        if not left and right<=0:
                            raise ArithmeticError("Zero to a nonpositive power is undefined in this calculator.")
                        if max(left.numerator.bit_length(),left.denominator.bit_length())*max(1,abs(right.numerator))>512:
                            raise ArithmeticError("That power exceeds my bounded exact calculator.")
                        value=left**right.numerator
                    else:
                        value = op(left,right)
                    steps.append(f"{_exact_render(left)} {glyph} {_exact_render(right)} = {_exact_render(value)}")
                    return value
                raise ValueError("unsupported numeric expression")

            values.append(run(node))
            expressions.append(source.replace("**","^").translate(str.maketrans({"*":"×","/":"÷","-":"−"})))
        if not steps:
            return None
        rendered = tuple(_exact_render(value) for value in values)
        numeric = " = ".join(expressions)
        proof = {"operation":"exact_expression", "status":"supported", "source":"local_deterministic",
                 "evidence":[text], "numeric_expression":numeric, "calculation_steps":steps}
        if statement:
            correct = values[0] == values[1]
            proof.update(operation="arithmetic_equality", equality_correct=correct)
            explanation = f"Both sides evaluate exactly to {rendered[0]} and {rendered[1]}."
            result = f"Yes. Both sides equal {rendered[0]}." if correct else f"No. The left side is {rendered[0]}; the right side is {rendered[1]}."
        else:
            explanation = f"{expressions[0]} = {rendered[0]}. Calculated exactly."
            result = rendered[0]
            # The previous symbolic calculator displayed integral results
            # from division or decimal notation with a trailing .0. Preserve
            # that UI contract without converting or rounding the rational.
            if fractional_notation and values[0].denominator == 1:
                result = str(values[0].numerator) + ".0"
        proof["explanation"] = (". ".join(steps) + ". " + explanation if statement or len(steps)>1 or ("^" in text and not steps[-1].endswith(" = "+rendered[0]))
                                else steps[0] + ". Calculated exactly.")
        return result, proof
    except ZeroDivisionError:
        return "I can't divide by zero.", None
    except ArithmeticError as error:
        return str(error),None
    except (SyntaxError,ValueError,TypeError,OverflowError,RecursionError):
        return None


# Fixed grammar is compiled once, outside per-turn regex-cache probes.
_VERBAL_TOKEN_GRAMMAR=r"\b(?:multiplied by|divided by|is equal to|equal to|equals|plus|minus|times|x)\b|[+×*/÷−=()]|(?<![a-wy-z])-(?![a-wy-z])|(?<=\d)x\b"
_VERBAL_SOLVE=re.compile(r"(?:solve for x|solve(?: the equation)?|what is x if|x if)[:,]?\s+(.+)")
_VERBAL_OPERATOR=re.compile(r"\b(?:equals|equal to|plus|minus|times|multiplied by|divided by)\b")
_VERBAL_VARIABLE=re.compile(r"\bx\b|(?<=\d)x")
_VERBAL_NEGATIVE=re.compile(r"negative ("+_NUMBER_DIGITS+r")")
_VERBAL_TOKENS=re.compile(_VERBAL_TOKEN_GRAMMAR)


def _verbal_linear(command):
    """Normalize a complete explicitly requested one-variable equation.

    The existing affine AST verifier does all solving; this only maps
    recognized operator and number tokens. No prose extraction or units.
    """
    if len(command)>140:return None
    requested=_VERBAL_SOLVE.fullmatch(command.strip().lower().rstrip(".?! "))
    if not requested:return None
    body=requested[1]
    if not _VERBAL_OPERATOR.search(body):return None
    if not _VERBAL_VARIABLE.search(body):return None
    ops={"plus":"+","minus":"-","times":"*","multiplied by":"*","divided by":"/",
         "equals":"=","is equal to":"=","equal to":"="}
    pos=0;parts=[]
    def operand(raw):
        raw=raw.strip()
        if mixed:=_VERBAL_NEGATIVE.fullmatch(raw):
            if mixed[1].startswith("-"):return None
            raw="-"+mixed[1]
        return _number_operand(raw) if raw else ""
    for token in _VERBAL_TOKENS.finditer(body):
        chunk=operand(body[pos:token.start()])
        if chunk is None:return None
        if chunk:parts.append(chunk)
        symbol=ops.get(token[0],token[0]).translate(str.maketrans({"×":"*","÷":"/","−":"-"}))
        parts.append(symbol);pos=token.end()
    chunk=operand(body[pos:])
    if chunk is None:return None
    if chunk:parts.append(chunk)
    # Disallow adjacent numeric chunks, and ambiguous adjacency of variables.
    if any(a=="x" and b=="x" for a,b in zip(parts,parts[1:])):return None
    normalized=" ".join(parts)
    if normalized.count("=")!=1:return None
    return normalized


def linear_equation_proof(command):
    """Bounded one-variable affine equations; exact arithmetic, never eval.

    Structural coefficients and point evaluations must agree; substitution
    checks the unique solution against both original expressions. This is
    one deterministic proof over shared premises, not independent sources.
    """
    text=command.strip().lower().rstrip(".?! ")
    original=text
    if (verbal:=_verbal_linear(text)) is not None:
        text=verbal
    text=re.sub(r"^(?:solve for x|solve(?: the equation)?|what is x if|x if)[:,]?\s*","",text)
    text=text.translate(str.maketrans({"×":"*","÷":"/","−":"-"}))
    if text.startswith(r"\(") and text.endswith(r"\)"):
        text=text[2:-2]
    if len(text)>140 or text.count("=")!=1 or "x" not in text or not re.fullmatch(r"[0-9x\s.,+*/()=\-]+",text):
        return None
    if "**" in text or "//" in text:
        return None
    try:
        if re.search(r"[0-9.,]\s+[0-9.,]",text):
            return None
        compact=re.sub(r"\s+","",_normalize_literals(text))
    except ValueError:
        return None
    compact=re.sub(r"(?<=[0-9x)])(?=[x(])","*",compact)
    compact=re.sub(r"(?<=\))(?=[0-9])","*",compact)
    left,right=compact.split("=")
    try:
        nodes=[ast.parse(part,mode="eval").body for part in (left,right)]
        if sum(sum(1 for _ in ast.walk(node)) for node in nodes)>64:
            return None

        def number(node,source):
            token=ast.get_source_segment(source,node)
            if not token or not re.fullmatch(r"(?:\d{1,12}(?:\.\d{1,8})?|\.\d{1,8})",token):
                raise ValueError("unsupported numeric literal")
            return Fraction(token)

        def affine(node,source):
            if isinstance(node,ast.Constant) and type(node.value) in {int,float}:
                return Fraction(0),number(node,source)
            if isinstance(node,ast.Name) and node.id=="x":
                return Fraction(1),Fraction(0)
            if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.UAdd,ast.USub)):
                a,b=affine(node.operand,source)
                return (-a,-b) if isinstance(node.op,ast.USub) else (a,b)
            if not isinstance(node,ast.BinOp):
                raise ValueError("unsupported expression")
            a,b=affine(node.left,source)
            c,d=affine(node.right,source)
            if isinstance(node.op,ast.Add):return a+c,b+d
            if isinstance(node.op,ast.Sub):return a-c,b-d
            if isinstance(node.op,ast.Mult) and not (a and c):return a*d+b*c,b*d
            if isinstance(node.op,ast.Div) and not c:
                if not d:raise ZeroDivisionError
                return a/d,b/d
            raise ValueError("not affine over a defined domain")

        def at(node,source,x):
            if isinstance(node,ast.Constant) and type(node.value) in {int,float}:return number(node,source)
            if isinstance(node,ast.Name) and node.id=="x":return x
            if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.UAdd,ast.USub)):
                y=at(node.operand,source,x)
                return -y if isinstance(node.op,ast.USub) else y
            if isinstance(node,ast.BinOp):
                op={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv}.get(type(node.op))
                if op:return op(at(node.left,source,x),at(node.right,source,x))
            raise ValueError("unsupported substitution")

        a,b=affine(nodes[0],left);c,d=affine(nodes[1],right)
        slope,intercept=a-c,b-d
        def residual(x):return at(nodes[0],left,x)-at(nodes[1],right,x)
        r0,r1=residual(Fraction(0)),residual(Fraction(1))
        if r0!=intercept or r1-r0!=slope:
            return "The two bounded verification paths disagree; I won't guess a solution.",None
        proof={"operation":"linear_equation","status":"supported","source":"local_deterministic","evidence":[original if verbal is not None else text],
               "numeric_expression":compact,"normalized_coefficients":[str(slope),str(intercept)],
               "verification_paths":["affine reduction","two point evaluation after affine validation"]}
        if not slope:
            if intercept:
                proof["solution_kind"]="none"
                proof["explanation"]="The variable cancels, leaving a nonzero constant equal to zero. There is no solution."
                return "No solution. "+proof["explanation"],proof
            proof["solution_kind"]="all"
            proof["explanation"]="Both sides have the same affine coefficients. Every real value of x satisfies this equation."
            return "Infinitely many solutions. "+proof["explanation"],proof
        x=-intercept/slope
        l,r=at(nodes[0],left,x),at(nodes[1],right,x)
        if l!=r:
            return "Substitution did not verify the proposed solution. I won't guess.",None
        value=_exact_render(x)
        proof.update(solution_kind="unique",solution=str(x),substitution={"left":str(l),"right":str(r)},
                     explanation=f"Collect like terms: ({_exact_render(slope)})x + ({_exact_render(intercept)}) = 0. x = {value}. Substitution gives {_exact_render(l)} = {_exact_render(r)}.")
        return f"x = {value}. "+proof["explanation"],proof
    except ZeroDivisionError:
        return "I can't solve an equation containing division by zero.",None
    except (SyntaxError,ValueError,TypeError,OverflowError,RecursionError):
        return None


_ROOT_QUERY=re.compile(r"(?:the )?square root of (.+)")
_POWER_QUERY=re.compile(r"(.+?) (?:to the power of|raised to the power of) (.+)")
_POWER_SHORT_QUERY=re.compile(r"(.+?)(?: (squared|cubed)|([²³]))")


def _explicit_power_root(text):
    """Single explicit bounded power/root; never guess operations in prose."""
    if len(text)>140 or not (text.startswith(("square root of ", "the square root of ")) or " to the power of " in text or text.endswith((" squared", " cubed", "²", "³"))):
        return None
    root=_ROOT_QUERY.fullmatch(text)
    power=_POWER_QUERY.fullmatch(text)
    short=_POWER_SHORT_QUERY.fullmatch(text)
    if not (root or power or short):return None
    base=_number_operand((root or power or short)[1])
    if base is None:return None
    if root:
        value=Fraction(base)
        if value<0:return "That has no real square root.",None
        a,b=isqrt(value.numerator),isqrt(value.denominator)
        if a*a!=value.numerator or b*b!=value.denominator:
            # Integer scaling gives a rigorous eight-place truncation, not a
            # guessed float. Mark approximation explicitly, never teach it as exact.
            scale=10**8
            approx=isqrt((value.numerator*scale*scale)//value.denominator)
            return f"√({base}) is approximately {approx//scale}.{approx%scale:08d} (truncated to eight decimal places).",None
        result=Fraction(a,b);expr=f"√({base})"
        rendered=_exact_render(result)
        proof={"operation":"word_arithmetic","status":"supported","evidence":[text],"numeric_expression":expr,
               "explanation":f"{rendered} × {rendered} = {_exact_render(value)}. The principal square root is {rendered}.",
               "source":"local_deterministic"}
        return rendered,proof
    exp=_number_operand(power[2]) if power else ("2" if short[2]=="squared" or short[3]=="²" else "3")
    if exp is None:return None
    exponent=Fraction(exp)
    if exponent.denominator!=1 or abs(exponent)>12:return "Power exponents must be integers from -12 to 12.",None
    answer=_exact_numeric_expression(f"({base}) ^ ({exponent.numerator})")
    if answer and answer[1]:
        answer[1]["evidence"]=[text]
    return answer


def arithmetic_proof(command):
    """Exact bounded fraction arithmetic and explicit aggregate-count requests.

    Do not extract numbers from arbitrary prose, infer units, or execute code.
    Other arithmetic remains on the established calculator path.
    """
    text = _math_body(command)
    if comparison := _pressure_equality(text):
        return comparison
    if linear:=linear_equation_proof(text):
        return linear
    # Verify a complete equality followed by a natural confirmation question.
    # Do not strip a suffix from arbitrary prose or turn it into a calculation.
    confirmation = re.fullmatch(r"(.+?)[.;]\s*(?:is that (?:right|correct|true)|is this (?:right|correct|true)|am i (?:right|correct))", text)
    if confirmation:
        checked = _word_arithmetic(confirmation[1].strip()) or _exact_numeric_expression(confirmation[1].strip())
        if checked and checked[1] and checked[1].get("operation") == "arithmetic_equality":
            return checked
    if word_calculation := _word_arithmetic(text):
        return word_calculation
    if directed := _directed_arithmetic(text):
        return directed
    if power:=_explicit_power_root(text):
        return power
    number = _NUMBER_DIGITS
    fraction = rf"(-?{_INTEGER_DIGITS})(?:\s*/\s*|\s+over\s+)({_INTEGER_DIGITS})"
    operation = None
    match = re.fullmatch(rf"{fraction}\s+of\s+({number})", text)
    if match:
        a, b, c = (v.replace(",", "") for v in match.groups())
        if int(b) == 0:
            return "I can't divide by zero.", None
        value = Fraction(int(a), int(b)) * Fraction(c)
        operation, expression = "fraction_of", f"({a}/{b}) × {c}"
    else:
        match = re.fullmatch(rf"{fraction}\s*(\+|-|\*|×|/|÷|plus|minus|times|divided by)\s*{fraction}", text)
        if match:
            a, b, op, c, d = match.groups()
            # Unparenthesized all-numeric slash chains obey the normal
            # left-to-right division rule. Use parentheses or explicit
            # verbal "over ... divided by ..." to divide two fractions.
            if op in {"/","÷"} and not re.search(r"\bover\b",text):
                return _exact_numeric_expression(text)
            a, b, c, d = (v.replace(",", "") for v in (a,b,c,d))
            if not int(b) or not int(d) or (op in {"/","÷","divided by"} and not int(c)):
                return "I can't divide by zero.", None
            left, right = Fraction(int(a), int(b)), Fraction(int(c), int(d))
            normalized = {"plus":"+","minus":"-","times":"*","×":"*","divided by":"/","÷":"/"}.get(op,op)
            value = {"+":operator.add,"-":operator.sub,"*":operator.mul,"/":operator.truediv}[normalized](left,right)
            operation, expression = "exact_fraction", f"({a}/{b}) {normalized} ({c}/{d})"
        else:
            if calculation := _exact_numeric_expression(text):
                return calculation
            # Only explicit counts of common discrete objects, in one container.
            # Unit labels, quantities per item, exclusions and rates aren't counts.
            count_digits = r"(?:[1-9][0-9]{0,2}(?:,[0-9]{3}){1,2}|\d{1,9})"
            objects = r"(?:bolts?|washers?|screws?|nuts?|nails?|buttons?|beads?|marbles?|coins?|blocks?|toys?|pencils?|pens?|crayons?|apples?|pears?|oranges?|books?|cards?|stones?|shells?|cups?|plates?)"
            count = re.fullmatch(rf"(?:a|the) (?:box|bag|basket|tray|bin|container|crate) (?:contains|holds|has) ({count_digits}) {objects} and ({count_digits}) {objects}[.;]\s*how many (?:(?:separate|individual) )?(?:parts|items|objects|pieces|things) (?:are there|does it contain|are in (?:it|the (?:box|bag|basket|tray|bin|container|crate))) (?:in total|altogether|all together)", text)
            if not count:
                # A second, bounded natural form: a two-group discrete
                # count with optional literal material/color descriptors.
                # The question must refer to the same container (or "it").
                descriptors = r"(?:(?:ceramic|wooden|plastic|metal|glass|paper|red|blue|green|yellow|white|black|brown|silver|golden|large|small) )?(?:bowls?|" + objects + ")"
                natural = re.fullmatch(
                    rf"(?:a|the) (?P<container>box|bag|basket|tray|bin|container|crate) (?:contains|holds|has) (?P<a>{count_digits}) {descriptors} and (?P<b>{count_digits}) {descriptors}[.;]\s*how many (?:(?:separate|individual) )?(?:parts|items|objects|pieces|things) (?:are there|does it contain|are in (?:it|the (?P=container)))(?: in total| altogether| all together)?",
                    text)
                if not natural:
                    return None
                a,b = natural["a"], natural["b"]
            else:
                a,b = count.groups()
            a,b = a.replace(",",""),b.replace(",","")
            value = Fraction(int(a)+int(b))
            operation, expression = "total_count", f"{a} + {b}"
    rendered = str(value)
    return rendered, {"operation":operation,"status":"supported","evidence":[text],
                      "explanation":f"{expression} = {rendered}. Calculated exactly using the supplied numbers.",
                      "source":"local_deterministic"}


def _tools(command, clock=None):
    clock_command = command.replace("'", "").replace("’", "")
    if clock_command in ("what time is it", "what is the time", "whats the time"):
        return (clock.local() if clock else datetime.now()).strftime("It is %I:%M %p.")
    if clock_command in ("what is the date", "what is todays date", "whats todays date", "whats the date", "what day is it"):
        return (clock.local() if clock else datetime.now()).strftime("Today is %A, %B %d, %Y.")
    relative = re.fullmatch(r"what (?:day|date) (?:is|was|will be) (yesterday|today|tomorrow|\d{4}-\d{2}-\d{2})",clock_command)
    if relative and clock:
        try: return clock.day(relative[1]).strftime("%A, %B %d, %Y.")
        except ValueError: return "Please give a valid calendar date."
    sum_text = re.sub(r"^(what is|what's|whats|calculate)\s+", "", command.replace("’", "'"))
    sum_text = sum_text.translate(str.maketrans({"×":"*", "÷":"/", "−":"-"}))
    if percentage := percentage_proof(sum_text):
        return percentage[0]
    if exact := arithmetic_proof(sum_text):
        return exact[0]
    return None


def _stuck_target(rest, titles):
    """Split what follows "blocked 2" into (plan name, reason). Reason None means unclear."""
    rest = rest.strip()
    if rest.startswith(":"):
        return None, rest[1:].strip()
    opening = re.match(r"(?:in|on)\s+", rest, re.I)
    if not opening:
        return None, re.sub(r"^because\s+", "", rest, flags=re.I)
    tail = rest[opening.end():]
    parts = re.split(r"\s*:\s*|\s+because\s+", tail, maxsplit=1, flags=re.I)
    lowered = tail.lower()
    if len(parts) == 2:
        return parts[0], parts[1].strip()
    if any(lowered in title.lower() for title in titles):
        return tail, ""
    for title in sorted(titles, key=len, reverse=True):
        if lowered.startswith(title.lower() + " "):
            return title, tail[len(title):].strip(" ,;-")
    words = {w for title in titles for w in re.findall(r"\w{3,}", title.lower())} - {"the", "and", "for", "my"}
    first = re.findall(r"\w+", lowered)[:2]
    if words.intersection(first):  # looks like part of a plan name run into the reason
        return None, None
    return None, rest


def _plans(application, agent_id, text, command):
    plan = re.match(r"plan:\s*([^=]+?)\s*=\s*(.+)", text, re.I | re.S)
    done = re.fullmatch(r"(?:step )?done (?:step )?(\d{1,3})(?: (?:in|on) ([^:]+?))?(?:\s*:\s*(.+))?",
                        text if ":" in text else text.rstrip(".?! "), re.I | re.S)
    upcoming = re.fullmatch(r"(?:next step|whats next|what's next|what is next|what is the next step)"
                            r"(?: (?:in|on|for) (.+))?", command)
    aside = re.fullmatch(r"(?:drop|pause) plan(?: (.+))?", command)
    resume = re.fullmatch(r"resume plan(?: (.+))?", command)
    stuck = re.fullmatch(r"(?:step )?blocked (\d{1,3})(?:(?=\s*:)|\s+|$)(.*)", text.rstrip(".?! "), re.I | re.S)
    depends = re.fullmatch(r"dependencies(?: (?:in|on) ([^:]+?))?\s*:\s*(.+)", text, re.I | re.S)
    ready = re.fullmatch(r"ready steps(?: (?:in|on|for) (.+))?", command)
    start = re.fullmatch(r"start step (\d{1,3})(?: (?:in|on) (.+))?", command)
    retry = re.fullmatch(r"retry step (\d{1,3})(?: (?:in|on) ([^:]+?))?\s*:\s*(.+)", text, re.I | re.S)
    revise = re.fullmatch(r"revise step (\d{1,3})(?: (?:in|on) ([^:]+?))?\s*:\s*(.+)", text, re.I | re.S)
    if not (plan or done or stuck or upcoming or aside or resume or depends or ready or start or retry or revise or command == "show plans"):
        if command.startswith("dependencies"):
            return "Use Dependencies in plan name: 2 <- 1; 3 <- 1,2 (or 2 <- none)."
        if command.startswith("retry step"):
            return "Use Retry step N in plan name: explain what changed and why retry is justified."
        if command.startswith("revise step"):
            return "Use Revise step N in plan name: new title."
        return None
    if plan:
        steps = [step.strip() for step in plan.group(2).split(";") if step.strip()]
        if not plan.group(1).strip():
            return "A plan needs a name: Plan: title = first step; second step"
        if not 1 <= len(steps) <= 50 or len(plan.group(1)) > 200 or any(len(x) > 200 for x in steps):
            return "Use 1 to 50 steps, each under 200 characters, separated by ;"
        application.create_plan(agent_id, plan.group(1), steps)
        return "Plan saved."
    planner = application.runtime.task_planning_access(agent_id, adapter=application._adapters[agent_id])
    everything = planner.list_plans()  # newest first
    open_plans = [p for p in everything if p["status"] not in ("completed", "paused")]
    named = ((done and done.group(2)) or (upcoming and upcoming.group(1)) or
             (aside and aside.group(1)) or (resume and resume.group(1)) or
             (depends and depends.group(1)) or (ready and ready.group(1)) or
             (start and start.group(2)) or (retry and retry.group(2)) or (revise and revise.group(2)))
    reason = ""
    if stuck:
        picked, reason = _stuck_target(stuck.group(2), [p["title"] for p in open_plans])
        if reason is None:
            return f"I'm not sure which plan you mean, so I changed nothing. Say: blocked {stuck.group(1)} in <plan name>: reason"
        named = picked
    if named:
        pool = [p for p in everything if p["status"] == "paused"] if resume else open_plans
        wanted = named.strip().lower()
        matches = [p for p in pool if p["title"].lower() == wanted] \
            or [p for p in pool if wanted in p["title"].lower()]
        if not matches:
            return f"I found no {'set-aside' if resume else 'unfinished'} plan matching '{named}'."
        if len({p["title"].lower() for p in matches}) > 1:  # same name twice: take the newest
            return "That matches more than one plan: " + ", ".join(p["title"] for p in matches[:5])
        if resume:
            everything = matches[:1]
        else:
            open_plans = matches[:1]
    if resume:
        paused = [p for p in everything if p["status"] == "paused"]
        if not paused:
            return "No plan is set aside."
        try:
            planner.resume(paused[0]["plan_id"])
        except (PermissionError, ValueError, KeyError) as error:
            return f"I couldn't resume that plan: {error}"
        return f"Back to {paused[0]['title']}. Say 'show plans' to see it."
    if not open_plans:
        return "You have no unfinished plans."
    current = open_plans[0]
    plan_id, title = current["plan_id"], current["title"]
    indexed = {step["step_id"]: number for number, step in enumerate(current["steps"], 1)}
    by_id = {step["step_id"]: step for step in current["steps"]}
    dag = DAGTaskOrchestrator.dependency_controlled(current)
    def recovery(step_id):
        if agent_id!="mochi-local" or application.runtime.consent_ledger is not None:
            return ""
        from .task_memory_panel import handle
        try:
            result=handle(application,agent_id,f"Task alternatives {plan_id}:{step_id}")
            return "\n"+result if result else ""
        except (ValueError,KeyError,PermissionError,OSError):
            return "\nI couldn't safely inspect alternatives. The existing verification gate remains in place."

    try:
        if aside:
            planner.set_plan_status(plan_id, "paused")
            return f"I set {title} aside. Say 'resume plan' to bring it back."
        if depends:
            mapping = {}
            for part in depends[2].split(";"):
                entry = re.fullmatch(r"\s*(\d{1,3})\s*<-\s*(none|\d{1,3}(?:\s*,\s*\d{1,3})*)\s*", part, re.I)
                if not entry:
                    raise ValueError("Use step numbers: 2 <- 1; 3 <- 1,2, or 2 <- none.")
                number = int(entry[1])
                required = [] if entry[2].lower() == "none" else [int(v) for v in entry[2].split(",")]
                if not 1 <= number <= len(current["steps"]) or any(not 1 <= v <= len(current["steps"]) for v in required):
                    raise ValueError("Every referenced step number must exist in that plan.")
                step_id = current["steps"][number - 1]["step_id"]
                if step_id in mapping:
                    raise ValueError("List each edited step only once.")
                mapping[step_id] = [current["steps"][v - 1]["step_id"] for v in required]
            planner.set_dependencies(plan_id, mapping)
            return f"Dependency plan updated for {title}. Listed prerequisites saved; say Ready steps to see the runnable work."
        if ready:
            if not dag:
                return "This is a simple checklist. To schedule dependencies, use Dependencies: 2 <- 1 before starting."
            schedule = DAGTaskOrchestrator.schedule(current)
            lines = [f"Ready steps for {title} (longest remaining chain of steps first, not estimated time):"]
            lines.extend(f"- {indexed[key]}. {by_id[key]['title']} (chain: {schedule['remaining_chain_steps'][key]} steps)"
                         for key in schedule["ready"])
            if not schedule["ready"]:
                lines.append("None are ready to start.")
            for key in schedule["in_progress"]:
                lines.append(f"In progress: {indexed[key]}. {by_id[key]['title']}")
            for key in schedule["blocked"]:
                lines.append(f"Blocked: {indexed[key]}. {by_id[key]['title']}: {by_id[key]['note'] or 'no reason given'}")
            for key in schedule["waiting"]:
                waiting = ", ".join(str(indexed[dep]) for dep in schedule["waiting_on"][key])
                lines.append(f"Waiting: {indexed[key]}. {by_id[key]['title']} (requires steps {waiting})")
            return "\n".join(lines)
        if upcoming:
            pending = DAGTaskOrchestrator.next_candidate(current)
            if not pending:
                return f"{title} has no runnable steps remaining."
            step = pending["title"]
            if pending["status"] == "blocked":
                step += f" (stuck: {pending['note'] or 'no reason given'})"
            if dag:
                number = indexed[pending["step_id"]]
                if pending["status"] == "blocked":
                    return (f"No steps are ready for {title}. Review blocked step {number}: {step}. "
                            "Use Retry step N: reason after reviewing the obstacle.")
                if pending["status"] == "in_progress":
                    return f"No additional steps are ready for {title}; step {number} is in progress: {step}."
                return f"Next for {title}: {step} (step {number} is ready). Say Start step {number} to track it."
            return f"Next for {title}: {step}. Say 'done' and its number when it's finished."
        action = stuck or done or start or retry or revise
        if action:
            number = int(action[1])
            if not 1 <= number <= len(current["steps"]):
                return "That plan has no step with that number."
            step = current["steps"][number - 1]
            key = step["step_id"]
            if stuck:
                reason = reason[:500]
                if dag:
                    planner.block_task(plan_id, key, reason=reason)
                else:
                    planner.update_step(plan_id, key, "blocked", note=reason)
                return f"Step {number} of {title} is marked as stuck." + (f" Reason: {reason}" if reason else "") + recovery(key)
            if done:
                evidence = (done[3] or "").strip()
                if dag:
                    if not evidence:
                        return f"Dependency-controlled completion requires your observed result: Done {number} in {title}: evidence" + recovery(key)
                    updated = planner.complete_task(plan_id, key, evidence=evidence)
                else:
                    updated = planner.update_step(plan_id, key, "completed", note=evidence)
                finished = " The whole plan is complete!" if updated["status"] == "completed" else ""
                return f"Step {number} of {title} is done.{finished}"
            if start:
                planner.start_task(plan_id, key)
                return f"Step {number} of {title} is marked in progress. No external action was run."
            if retry:
                if agent_id != "mochi-local":
                    raise PermissionError("Only the authorized local owner may approve a retry from chat.")
                application.runtime._require_operator_session(None, "agent.manage", legacy_authorized=True)
                application.runtime._assert_audit_healthy()
                planner.review_failure(plan_id, key, review=retry[3], retry=True, operator_authorized=True)
                return f"Step {number} of {title} reviewed and returned to pending. It must still be ready before starting; nothing has run."
            if revise:
                if step.get("status") != "pending":
                    raise PermissionError("Only pending steps can be revised here; review a blocked step before retry.")
                planner.revise_step(plan_id, key, title=revise[3])
                return f"Step {number} of {title} revised. Its prerequisite links are unchanged."
        lines = []
        for item in open_plans[:5]:
            lines.append(item["title"])
            mode = DAGTaskOrchestrator.dependency_controlled(item)
            schedule = DAGTaskOrchestrator.schedule(item) if mode else None
            positions = {step["step_id"]: number for number, step in enumerate(item["steps"], 1)}
            for number, step in enumerate(item["steps"], 1):
                mark = {"completed": "x", "blocked": "!"}.get(step["status"], " ")
                why = f" (stuck: {step['note']})" if step["status"] == "blocked" and step["note"] else ""
                if mode:
                    key = step["step_id"]
                    if key in schedule["ready"]:
                        mark = "r"
                    elif key in schedule["in_progress"]:
                        mark = ">"
                    elif key in schedule["waiting"]:
                        mark = "~"
                    prereqs = ", ".join(str(positions[dep]) for dep in step.get("depends_on", []))
                    if prereqs:
                        why += f" (requires {prereqs})"
                lines.append(f"  [{mark}] {number}. {step['title']}{why}")
        if len(open_plans) > 1:
            lines.append(f"Commands use the top plan. To pick another: done 1 in {open_plans[1]['title']}")
        return "\n".join(lines)
    except (PermissionError, ValueError, KeyError) as error:
        return f"I couldn't update or schedule that plan: {error}" + (recovery(key) if done and "key" in locals() else "")


def _web(application, text, command, agent_id="mochi-local"):
    if (agent_id!="mochi-local" or application.runtime.consent_ledger is not None) and re.match(r"^(?:read|find):",text,re.I):
        return "Source access requires authorized local owner access."
    read = re.fullmatch(r"read:\s*(\S+)", text, re.I)
    if read:
        import os
        if os.environ.get("MOCHI_OFFLINE_LOCK") == "1":
            return "Offline lock is active; web reads are disabled."
        try:
            result = SourceScanner(application.knowledge_ledger).scan(read.group(1))
        except ValueError as error:
            return f"I couldn't read that page. {error}"
        if result["duplicate"]:
            return "I already saved that version of the page."
        return (f"Saved {result['characters_extracted']:,} characters for you to review. "
                "Type 'show sources'.")
    find = re.fullmatch(r"find:\s*(.+)", text, re.I)
    if find:
        word = find.group(1).strip().casefold()
        entries = [(n["content"], "your notes") for n in application.runtime.memory.recall_agent(
            "mochi-local", limit=1000, category="note")]
        entries += [(o["content"], o["source_url"]) for o in application.knowledge_ledger.list_observations()]
        hits = []
        for content, source in reversed(entries):  # pages first, newest first
            for line in content.splitlines():
                if word in line.casefold():
                    start = max(0, line.casefold().find(word) - 60)
                    hits.append(f"- {line[start:start + 160].strip()}\n  (from {source})")
        return "\n".join(hits[:5]) if hits else "I found nothing saved about that."
    return knowledge.handle(application, text, owner=agent_id)


def _plain(text):
    """Make small differences in typing and spelling not matter."""
    text = text.strip().lower().replace("\u2019", "'").rstrip(".?! ")
    text = re.sub(r"\b(what|who|where)'?s\b", r"\1 is", text)
    return text.replace("favourite", "favorite").replace("colour", "color")


def _asked(question):
    """Return (thing, wants_a_name) for a question about "my ...", else None."""
    q = re.sub(r"^(hey |hi )?(mochi,? )?(can you |could you |please )?", "", _plain(question))
    q = re.sub(r"^(do you (know|remember)|tell me)( again)? ", "", q)
    current = re.fullmatch(r"(?:what|which) is my (?:current favorite ([a-z -]{2,40})|favorite ([a-z -]{2,40}) (?:now|currently|at the moment))", q)
    if current:
        return "favorite " + (current[1] or current[2]), False
    if q in ("who am i", "what am i called", "what do you call me", "my name"):
        return "name", False
    favorite = re.fullmatch(r"(?:what|which) ([a-z]{2,30}) (?:do i (?:like|enjoy) (?:best|most)|is my favorite)",q)
    if favorite:
        return "favorite "+favorite[1],False
    for pattern, wants_name in (
        (r"(?:what|who) is the name of my (.+)", True),
        (r"(?:what|who) is my (.+?)(?:'s name| called| named)", True),
        (r"(?:what|who) my (.+?)(?:'s name is| is called| is named)", True),
        (r"(?:what|who) is my (.+?)s name", True),
        (r"my (.+?)'s name", True),
        (r"(?:what|who|where) (?:is|are) my (.+)", False),
        (r"(?:what|who|where) my (.+?) (?:is|are)", False),
        (r"my (.+)", False),
    ):
        found = re.fullmatch(pattern, q)
        if found:
            return found.group(1), wants_name
    return None


def _location_recall(facts, question):
    """Exact saved object location; separate stored context from observation."""
    from mochi import consolidation
    q=consolidation.normalized(question)
    q=re.sub(r"^(?:could|can|would) you (?:tell me|remind me) ", "",q)
    asked=re.fullmatch(r"where (?:did i (?:put|leave|store|keep)|do i (?:keep|store)|is|are) (?:my |the )?([a-z][a-z -]{1,58})",q)
    # An explicit locked-out goal and key question can nominate a spare key.
    # Never infer a location from an unrelated note or claim access was granted.
    key_goal=re.fullmatch(r"i(?:'ve| have) locked myself out[.!] (?:any idea where a key might be|where (?:is|might be) (?:a|the|my) (?:spare )?key)",q)
    if not asked and not key_goal:
        return None
    wanted=asked[1] if asked else "spare key"
    patt=re.compile(r"(?:my |the )?([a-z][a-z -]{0,58}) (?:is|are|lives|live|is kept|are kept|is stored|are stored) (inside|in|under|on|by|near|at) ([a-z][a-z0-9 -]{0,76})",re.I)
    hits=[]
    for fact in facts:
        match=patt.fullmatch(consolidation.statement_normalized(fact))
        if (match and match[1].casefold()==wanted and consolidation._plain_object(match[3])
                and not consolidation._qualified(match[3])):
            value=(match[2].casefold(),match[3])
            if value not in hits: hits.append(value)
    if len(hits)>1:
        return "I have conflicting saved locations for that object: "+"; ".join(a+" "+b for a,b in hits)+". Which is current?"
    if hits:
        return f"Your saved note puts the {wanted} {hits[0][0]} {hits[0][1]}. I haven't checked its current location."
    return None


def _opening_recall(facts,question):
    """Exact opening/closing relation; no date or timezone inference."""
    q=_plain(question)
    asked=re.fullmatch(r"when does (?:the |my )?([a-z][a-z -]{1,50}) (open|close)",q)
    if not asked: return None
    found={}
    numbers=dict(zip("one two three four five six seven eight nine ten eleven twelve".split(),range(1,13)))
    for fact in facts:
        m=re.fullmatch(r"(?:the |my )?([a-z][a-z -]{1,50}) (opens|closes) at (\d{1,2}(?::\d{2})?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)(?: ?(am|pm))?",fact,re.I)
        if not m or m[1].casefold()!=asked[1] or m[2].casefold()!=asked[2]+"s": continue
        raw=m[3].casefold()
        clock=(str(numbers[raw]) if raw in numbers else raw).split(":")
        if not 0<=int(clock[0])<=23 or len(clock)>1 and not 0<=int(clock[1])<=59:continue
        if m[4] and not 1<=int(clock[0])<=12:continue
        key=(int(clock[0]),int(clock[1]) if len(clock)>1 else 0,(m[4] or "").casefold())
        found.setdefault(key,fact)
    if len(found)>1:
        return "I have conflicting or differently scoped saved times: "+"; ".join(found.values())+". Which is current? I haven't checked the actual schedule."
    if found:
        return "Your saved note says "+next(iter(found.values()))+". I haven't checked the actual schedule."
    return None


def _occupation_recall(facts, question):
    """Ask rather than merge people, jobs, or distinct times of employment."""
    target = memory.occupation_question(question)
    if target is None:
        return None
    role, name, past = target
    identities = {}
    jobs = {}
    for fact in facts:
        row = memory.family_occupation(fact)
        identity = row or memory.family_residence(fact) or memory.family_name(fact)
        if not identity:
            continue
        r, n = identity[:2]
        if (role and r != role) or (name and n.casefold() != name):
            continue
        key = (r, n.casefold())
        identities.setdefault(key, n)
        if row:
            jobs.setdefault(key, set()).add(row[2])
    if not identities and not role:
        return None  # don't intercept public biographical queries about arbitrary names
    if len(identities) > 1:
        return "Which relative do you mean? I have more than one matching name or relationship."
    if past:
        return "I don't have a dated work history for that relative. I won't infer a past job from an undated report."
    if not jobs:
        return "I don't have a saved occupation for that relative. I won't guess."
    key, values = next(iter(jobs.items()))
    label = "your " + key[0] + " " + identities[key]
    if len(values) > 1:
        return f"You told me about several occupations for {label}: " + "; ".join(sorted(values)) + ". Which are current?"
    return f"You told me {label} works as " + next(iter(values)) + ". I haven't checked whether that is still current."


def _from_notes(store, agent_id, question):
    """Answer a question about the user from saved notes. The newest note wins."""
    facts = [item["content"].strip().rstrip(".! ")
             for item in reversed([r for r in retrieval.owned(store, agent_id)
                                   if r.get("category") == "note" and r.get("trust") == "local"])]
    q = _plain(question)
    personal_q = re.sub(r"^(?:(?:can|could|would) you (?:tell me|remind me)|please tell me|do you remember) ", "", q)
    if location := _location_recall(facts,question):
        return location
    if schedule := _opening_recall(facts,question):
        return schedule
    # Name and descriptive color are separate roles; a pet named Orange is
    # not evidence for an orange coat.
    from mochi.claim_exchange import COLORS
    pet_q = re.fullmatch(rf"what colo[u]?r is my ({memory._PET_KIND})(?: ([a-z'-]+))?", personal_q)
    if not pet_q:
        pet_q = re.fullmatch(rf"is my ({memory._PET_KIND})(?: ([a-z'-]+))? (?:{COLORS})(?: or (?:{COLORS}))?", personal_q)
    if pet_q:
        kind,name=pet_q[1],pet_q[2] or ""
        if memory.ambiguous_pet_color(facts,kind,name):
            return f"Which {kind} do you mean?"
        values={parsed[2] for fact in facts if (parsed:=memory.pet_color(fact)) and parsed[:2]==(kind,name)}
        if len(values)==1:
            return "You told me your "+kind+(" "+name.title() if name else "")+" is "+next(iter(values))+"."
        if len(values)>1:
            return "Your saved color descriptions differ: "+", ".join(sorted(values))+". Which is current?"
    color_q=re.fullmatch(r"what color (?:is|are) my ([a-z][a-z -]{1,40})",personal_q)
    if color_q:
        pattern=re.compile(rf"my {re.escape(color_q[1])} (?:is|are) ({COLORS})",re.I)
        values=set()
        for fact in facts:
            match=pattern.fullmatch(fact)
            if match and match[1]==match[1].casefold():
                values.add("gray" if match[1]=="grey" else match[1])
        if len(values)>1:
            return "Your saved color descriptions differ: "+", ".join(sorted(values))+". Which is current?"
        if values:
            return f"You told me your {color_q[1]} is {next(iter(values))}."
    role = re.fullmatch(rf"(?:(?:which|what) city is my ({memory._FAMILY_ROLE}) in|where does my ({memory._FAMILY_ROLE}) live|(?:which|what) city does my ({memory._FAMILY_ROLE}) live in|where my ({memory._FAMILY_ROLE}) lives)", personal_q)
    named = re.fullmatch(r"(?:where does ([a-z'-]{1,30}) live|(?:which|what) city does ([a-z'-]{1,30}) live in)", personal_q)
    if role or named:
        selected = []
        requested_role = next((v for v in role.groups() if v), None) if role else None
        requested_name = next((v for v in named.groups() if v), None) if named else None
        for fact in facts:
            resident = memory.family_residence(fact)
            if resident is None and requested_role:
                # An explicitly saved role-only residence supplies the city,
                # not a person's identity. Never infer which named relative.
                unnamed = re.fullmatch(rf"my ({memory._FAMILY_ROLE}) lives in (.+)", fact, re.I)
                if unnamed and unnamed[1].casefold() == requested_role and re.fullmatch(
                        rf"{memory._PROPER}(?: {memory._PROPER}){{0,3}}", unnamed[2]):
                    resident = (requested_role, "", unnamed[2])
            if resident:
                r, name, city = resident
                if r == requested_role or (requested_name and name and name.casefold() == requested_name):
                    if resident not in selected:
                        selected.append(resident)
        if selected:
            def describe(resident):
                r,name,city=resident
                return f"{r}{' '+name if name else ''} lives in {city}"
            if len(selected) == 1:
                return f"You told me your {describe(selected[0])}."
            return "I have multiple relevant residence notes: " + "; ".join(
                describe(resident) for resident in selected[:8]) + ". Which one is current?"
        # Fall through to existing retrieval for exact other owner notes.
    family_question = re.fullmatch(rf"(?:what is my ({memory._FAMILY_ROLE})'s name|what is the name of my ({memory._FAMILY_ROLE})|what is my ({memory._FAMILY_ROLE}) called|who is my ({memory._FAMILY_ROLE})(?: again)?|what (?:name )?does my ({memory._FAMILY_ROLE}) go by)(?: again)?", personal_q)
    if family_question:
        role_name = next(v for v in family_question.groups() if v)
        names = list(dict.fromkeys(row[1] for fact in facts if (row := memory.family_name(fact)) and row[0] == role_name))
        names += [row[1] for fact in facts if (row := memory.family_residence(fact)) and row[0] == role_name and row[1] not in names]
        if names:
            alias = any((row:=memory.family_name(fact)) and row[0]==role_name and re.search(r"\bgoes by\b",fact,re.I) for fact in facts)
            if alias and len(names)==1:
                return "You told me your " + role_name + " goes by " + names[0] + "."
            return "You told me your " + role_name + (" is named " if len(names) == 1 else " names include ") + " and ".join(names[:8]) + "."
    pet_names = re.fullmatch(rf"(?:what are my ({memory._PET_KIND})s(?:' names| names| called)|what my ({memory._PET_KIND})s are called|what are the names of my ({memory._PET_KIND})s|what did i name my ({memory._PET_KIND})s)", personal_q)
    if not pet_names:
        pet_names = re.fullmatch(rf"(?:what did i name my ({memory._PET_KIND})|what is my ({memory._PET_KIND})'s name|what is my ({memory._PET_KIND}) called)", q)
    pet_count = re.fullmatch(rf"how many ({memory._PET_KIND})s (?:do i have|have i got|i have)", personal_q)
    if pet_names or pet_count:
        kind = next(v for v in (pet_names or pet_count).groups() if v)
        groups = [row for fact in facts if (row := memory.pet_group(fact)) and row[0] == kind]
        if groups:
            counts = {row[1] for row in groups}
            if len(counts) != 1:
                return f"I have conflicting saved counts for your {kind}s. Which is current?"
            count = next(iter(counts))
            if pet_count:
                return f"You told me you have {count} {kind}{'s' if count != 1 else ''}."
            named_groups = {row[2] for row in groups if row[2]}
            if len(named_groups) > 1:
                return f"I have conflicting saved name lists for your {kind}s. Which list is current?"
            if named_groups:
                names = next(iter(named_groups))
                return f"You told me your {kind}{'s' if count != 1 else ''} {'are' if count != 1 else 'is'} named " + " and ".join(names) + "."
            return f"You told me you have {count} {kind}{'s' if count != 1 else ''}, but haven't saved their names."
    if re.fullmatch(r"(?:do you know )?where (?:do i live|i live)", q):
        for fact in facts:
            found = re.fullmatch(r"i live (in|at|on|near) (.+)", fact, re.I)
            if found:
                return f"You live {found.group(1).lower()} {found.group(2)}."
        return None
    topic = memory.preference_topic(q)
    if memory.likes_query(q) or topic:
        from mochi import consolidation
        likes, dislikes = {}, set()
        for fact in facts:
            signature = consolidation.note_signature(fact)
            if signature[0] == "liking":
                likes.setdefault(signature[1], signature[1])
            elif signature[0] == "not-liking":
                dislikes.add(signature[1])
            elif match := re.fullmatch(r"i (like|love|enjoy|dislike|hate) (.+)", fact, re.I):
                key = consolidation.statement_normalized(match[2])
                if match[1].lower() in {"dislike", "hate"}:
                    dislikes.add(key)
                else:
                    likes.setdefault(key, match[2])
        if topic:
            matches = {}
            # Bound optional dictionary lookups; never turn a lexical match into
            # a new preference or a categorical assertion.
            for k in likes:
                if match := memory.preference_match(topic, k, lexical=False):
                    matches[k] = match
            for k in [key for key in likes if key not in matches][:40]:
                if match := memory.preference_match(topic, k):
                    matches[k] = match
            contested = [likes[k] for k in matches if k in dislikes]
            exact = [likes[k] for k, m in matches.items() if m == "wording" and k not in dislikes]
            related = [likes[k] for k, m in matches.items() if m == "lexical_hint" and k not in dislikes]
            lines = ["You told me you like: " + ", ".join(exact[:8]) + "."] if exact else []
            if related:
                lines.append("You told me you like: " + ", ".join(related[:8]) +
                             ". My local WordNet dictionary suggests a connection to " + topic +
                             "; I have not verified that this is the kind you meant.")
            if contested:
                lines.append("You have conflicting saved preferences about " + ", ".join(contested[:8]) +
                             ". Which is current?")
            if len(likes) - len(exact) > 40:
                lines.append("I checked literal matches and up to 40 recent lexical candidates.")
            return "\n".join(lines) or "I don't have a matching saved preference about " + topic + ". I won't guess."
        contested = [likes[k] for k in likes if k in dislikes]
        clear = [likes[k] for k in likes if k not in dislikes]
        lines = ["You like: " + ", ".join(reversed(clear)) + "."] if clear else []
        if contested:
            lines.append("You have conflicting saved preferences about " + ", ".join(contested)
                         + ". Which is current?")
        return "\n".join(lines) or None
    named_pet_question=re.fullmatch(rf"(?:what (?:name )?does my ({memory._PET_KIND}) go by|what is the name of my ({memory._PET_KIND}) again|what is my ({memory._PET_KIND}) called again)",personal_q)
    asked = (next(v for v in named_pet_question.groups() if v),True) if named_pet_question else _asked(question)
    if not asked:
        return None
    thing, wants_name = asked
    if thing.startswith("favorite "):
        values={slot[1] for fact in facts if (slot:=memory.slot_value(fact)) and slot[0]=="my "+thing}
        if len(values)>1:
            return "Your saved preferences disagree: "+", ".join(sorted(values))+". Which is current?"
        if values:
            return f"Your {thing} is {next(iter(values))}."
        if re.fullmatch(r"(?:what|which) is my (?:current favorite .+|favorite .+ (?:now|currently|at the moment))", q):
            return f"I don't have a current saved {thing}. I won't guess."
    unnamed = None  # "my dog is Rex" may or may not be giving a name
    for fact in facts:
        if thing.startswith("favorite ") and not fact.casefold().startswith("my fav"):
            slot = memory.slot_value(fact)
            if slot and slot[0] == "my " + thing:
                return f"Your {thing} is {slot[1]}."
        if thing == "name":
            called = re.fullmatch(r"(?:call me|i am called|i'm called) (.+)", fact, re.I)
            if called:
                return f"Your name is {called.group(1)}."
        found = re.fullmatch(r"my (.+?)('s name|s name)? (is|are)( called| named)? (.+)", fact, re.I)
        if not found or _plain(found.group(1)) != thing:
            continue
        named = bool(found.group(2) or found.group(4))
        if wants_name and not named:
            unnamed = unnamed or f"You told me your {thing} {found.group(3).lower()} {found.group(5)}."
            continue
        label = f"{thing}'s name" if named else thing
        return f"Your {label} {found.group(3).lower()} {found.group(5)}."
    return unnamed


def handle(application, agent_id, prompt):
    """Return a reply if the prompt is a memory command, otherwise None."""
    if not isinstance(prompt, str):
        return None
    text = prompt.strip()
    command = text.lower().rstrip(".?! ")
    answer = _tools(command, local_clock.clock_for(application))
    if answer:
        return answer
    if (dated := local_clock.recall_on(application,agent_id,text)) is not None:
        return dated
    if (routine := memory.routines(application, agent_id, text)) is not None:
        return routine
    store = application.runtime.memory

    def notes():
        return list(reversed(memory.notes(application, agent_id)[-10:]))  # newest first

    if memory.recollection_question(text):
        return "Are you asking me to recall a past event, or save a new fact? Nothing was saved."
    save = re.match(r"remember(?: that)?[:,]?\s+(.+)", text, re.I | re.S)
    if save:
        if _clean(save.group(1)) in ("", "that"):
            return "Tell me what to remember: Remember that ..."
        replaced = memory.save(application, agent_id, save.group(1))
        if replaced is None:
            return "I already have that."
        return "Okay, I will remember that." + (f" (Replaced: {'; '.join(replaced)})" if replaced else "")
    reply = memory.handle(application, agent_id, text, command)
    if reply:
        return reply
    if command == "forget that":
        saved = notes()
        if not saved:
            return "I have no notes to forget."
        retrieval.erase(store, saved[0]["memory_id"], agent_id)
        return "I forgot: " + saved[0]["content"]

    reply = _plans(application, agent_id, text, command)
    if reply:
        return reply
    reply = _web(application, text, command, agent_id)
    if reply:
        return reply
    if command == "help":
        return ("Remember that ...\nWhat do you remember?\nForget that\nForget note 1\nCorrect note 1: ...\nWhat did we talk about?\nSuggestions\nApprove suggestion 1\nReject suggestion 1\nApproved suggestions\nFrom now on, ...\nPreferences\nForget preference 1\nIdentity\nChange personality: ...\nIdentity history\nAuto approve on\nUndo lesson\nForget our conversation\n"
                "Teach: question = answer\nCheck lesson: question = proposed answer\nWhat did I teach you?\nForget lesson: question\n"
                "Reasoning feedback: useful / wrong (after a local proof)\nReasoning feedback status\n"
                "Interpret: request (advisory intent only)\nWrite a story about ...\nMake it shorter / Write the opposite\n"
                "Background: Write a long story about ...\nBackground status / Background result / Background cancel\n"
                "Draft an email to NAME: your supplied text\nTask alternatives PLAN:STEP\nEmotional guidance protocol\n"
                "Deferred recall / Deferred history\nRecheck deferred ID / Discard deferred ID\n"
                "Scrutinize source N: claim (read-only evidence and framing check)\n"
                "Show my routines\nRecall on yesterday\nRecall last 7 days\nRecall between 2026-01-01 and 2026-01-31: topic\n"
                "Plan: title = step; step\nShow plans\nDone 1\nNext step\nBlocked 2: reason\n"
                "Dependencies in plan: 2 <- 1; 3 <- 1,2\nReady steps\nStart step 1\nDone 1: evidence\nRetry step 1: review\nRevise step 1: title\n"
                "Help me plan ...\nSave plan\nDrop plan\nResume plan\nRead: https://...\nShow sources\nTrust source 1\nFact from 1 = ...\nFacts\nFind: word\n"
                "What is 12 x 8?\nWhat time is it?\nWhat is the date?\nWhat can you do?\nWhat don't you know?\nStatus\nWhere were we?\nObjective: ... because ...\nObjectives\nSuggestions\nDocuments\nRemove document 1\nPacks\nPack info 1\nWhere did that come from?\nPack review\nRemove pack 1\nTell me about ...\nNext part\nSearch documents: word\nAnalyze document 1: question / Analyze documents 1, 2: question\nAnalyze text: premises || Question: your question\nSet up voice\nCollective help")
    if command == "what did i teach you":
        from mochi import consolidation
        newest = {}
        for record, question, answer in reversed(memory.lessons(application, agent_id)):
            key = (consolidation.question_signature(question), consolidation.statement_normalized(answer))
            newest.setdefault(key, record)
        return "\n".join(f"- {r['content']} (you taught me, {r.get('created_at', '')[:10]})"
                         for r in newest.values()) or "No lessons yet."
    drop = re.fullmatch(r"forget lesson:\s*(.+)", text, re.I)
    if drop:
        found = memory.matching_lessons(application, agent_id, drop.group(1))
        for record, _, _ in found:
            retrieval.erase(store, record["memory_id"], agent_id)
        return "I forgot that lesson." if found else "I couldn't find that lesson."

    check = re.fullmatch(r"check lesson:\s*([^=]+?)\s*=\s*(.+)", text, re.I | re.S)
    if check:
        return memory.check_lesson(application, agent_id, check[1], check[2])
    if command.startswith("check lesson"):
        return "Use Check lesson: question = proposed answer."

    # Teaching works at once without changing model weights.
    lesson = re.fullmatch(r"teach:\s*([^=]+?)\s*=\s*(.+)", text, re.I | re.S)
    if text.lower().startswith("teach:"):
        if lesson:
            calculated = arithmetic_proof(lesson[1]) or percentage_proof(lesson[1])
            if calculated and calculated[1] is None:
                return "I can't verify that arithmetic result. "+calculated[0]+" Nothing saved."
            if calculated and calculated[1] and calculated[1].get("operation")=="linear_equation":
                return "This equation is handled by my exact local proof. "+calculated[1]["explanation"]+" Nothing saved."
            if calculated and calculated[1] and calculated[1].get("operation") in {"word_arithmetic", "percentage", "exact_fraction", "fraction_of", "exact_expression", "total_count", "percentage_change", "percentage_ratio"}:
                answer_text=lesson[2].strip().lower().rstrip(".?! ")
                if calculated[1]["operation"]=="percentage_ratio":
                    answer_text=re.sub(r"(?:%|\s+per\s*cent)$","",answer_text).strip()
                proposed = _number_operand(answer_text)
                if proposed is None:
                    explicit_fraction = re.fullmatch(rf"(-?{_INTEGER_DIGITS})\s*/\s*({_INTEGER_DIGITS})", answer_text)
                    if explicit_fraction and int(explicit_fraction[2].replace(",","")):
                        proposed = str(Fraction(*(int(v.replace(",","")) for v in explicit_fraction.groups())))
                if proposed is None or Fraction(proposed) != Fraction(calculated[0].rstrip("%")):
                    return f"I won't learn an incorrect or unverified arithmetic answer. {calculated[1]['explanation']} Nothing saved."
                return f"That result is already verified by local arithmetic. {calculated[1]['explanation']} Nothing saved."
        if not lesson or not (result := memory.save_lesson(application, agent_id, lesson[1], lesson[2])):
            return "A lesson needs both parts: Teach: question = answer"
        if result["status"] == "duplicate":
            return "I already have that lesson." + result["review"]
        if result["status"] == "updated":
            return "I updated that lesson. Before, the answer was: " + "; ".join(result["previous"]) + result["review"]
        return "Thanks, I learned that." + result["review"]
    if agent_id == "mochi-local" and application.runtime.consent_ledger is None and memory.occupation_question(text):
        facts = [r["content"] for r in memory.notes(application, agent_id)]
        if reply := _occupation_recall(facts, text):
            return reply
    return (memory.lesson_answer(application, agent_id, text)
            or memory.work_answer(application, agent_id, text)
            or memory.reported_placement(application, agent_id, text)
            or memory.stored_location(application, agent_id, text)
            or memory.pastimes(application, agent_id, text) or _from_notes(store, agent_id, text))
