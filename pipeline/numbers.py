"""Extract the numbers a sentence asserts, so facts can't invent or alter them."""
from __future__ import annotations

import re

_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: (i + 2) * 10 for i, w in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split())}
# 'first' and 'second' are left out: too often not a count ("a second").
_ORDINALS = {w: i + 3 for i, w in enumerate(
    "third fourth fifth sixth seventh eighth ninth tenth".split())}
_SCALES = {"hundred": 100, "thousand": 1_000, "million": 1_000_000,
           "billion": 1_000_000_000, "trillion": 1_000_000_000_000}
_OTHER = {"dozen": 12, "twice": 2, "thrice": 3}
_NUMBER = r"(?<!\d)[+-]?\d+(?:,\d{3})*(?:\.\d+)?"
_TOKEN = re.compile(_NUMBER + r"|[a-z]+|%")
_MEASURES = {
    "kg": "kg kilogram kilograms kilo kilos", "g": "g gram grams",
    "lb": "lb lbs pound pounds", "km": "km kilometre kilometres kilometer kilometers",
    "m": "m meter meters metre metres", "cm": "cm centimeter centimeters centimetre centimetres",
    "mi": "mi mile miles", "ft": "ft feet foot", "inches": "inches inch",
    "c": "c celsius", "f": "f fahrenheit", "%": "% percent",
    "day": "day days", "year": "year years", "hour": "hour hours",
    "minute": "minute minutes", "second": "second seconds",
}
_ALIASES = {word: unit for unit, words in _MEASURES.items() for word in words.split()}
_QUANTITY = re.compile(r"(" + _NUMBER + r"|(?<!\w)one)\s*(?:°|degrees?\s+)?([a-z]+|%)")


def _normalize(text: str) -> str:
    return text.lower().replace("−", "-").replace("–", " ")


def _measures(text: str) -> set[tuple[float, str]]:
    return {(1.0 if n == "one" else float(n.replace(",", "")), _ALIASES[unit])
            for n, unit in _QUANTITY.findall(_normalize(text)) if unit in _ALIASES}


def mismatched_units(fact: str, evidence: str) -> bool:
    cited = _measures(evidence)
    return any(any(n == value for value, _ in cited) and (n, unit) not in cited
               for n, unit in _measures(fact))


def numbers_in(text: str) -> set[float]:
    tokens = _TOKEN.findall(_normalize(text))
    found: set[float] = set()
    value: float | None = None

    def flush() -> None:
        nonlocal value
        if value is not None:
            found.add(float(value))
        value = None

    for i, tok in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if tok[-1].isdigit():
            flush()
            value = float(tok.replace(",", ""))
        elif (tok == "one" and value is None and nxt not in _SCALES and nxt not in _ALIASES
              and nxt not in {"degree", "degrees", "more", "less", "fewer", "times"}
              and (i == 0 or tokens[i - 1] not in {"over", "under", "than", "exactly", "only",
                                                  "least", "most", "about", "just"})):
            flush()
        elif tok in _UNITS or tok in _TENS:
            n = _UNITS.get(tok, _TENS.get(tok))
            if value is not None and value % 10 == 0 and value >= 20 and n < 10:
                value += n          # twenty-five
            elif value is not None and value >= 100 and value % 100 == 0:
                value += n          # three hundred five
            else:
                flush()
                value = n
        elif tok in _SCALES:
            value = (value if value is not None else 1) * _SCALES[tok]
        elif tok in _ORDINALS or tok in _OTHER:
            flush()
            found.add(float(_ORDINALS.get(tok, _OTHER.get(tok))))
        else:
            flush()
    flush()
    return found
