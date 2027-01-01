"""Small, dependency-free text utilities shared by grounding and filters."""
from __future__ import annotations

import re

_ABBREVIATIONS = re.compile(r"\b(e\.g|i\.e|etc|vs|Mr|Mrs|Dr|St|Mt|approx|ca|c|U\.S|U\.K)\.", re.I)
_SPLIT = re.compile(r"(?<=[.!?])[\"”']?\s+(?=[\"“']?[A-Z0-9])")
_STOPWORDS = frozenset(
    "a an the is are was were be been being of to in on at by for with and or but its it "
    "their them they this that these those has have had can could some many most very "
    "than as from about into over there which who".split()
)


def sentences(text: str) -> list[str]:
    protected = _ABBREVIATIONS.sub(lambda m: m.group(0).replace(".", "∯"), text)
    return [p.replace("∯", ".").strip() for p in _SPLIT.split(protected) if p.strip()]


def words(text: str) -> list[str]:
    return re.findall(r"[^\W\d_]+(?:['’][^\W\d_]+)?|\d[\d,.]*", text)


def stem(word: str) -> str:
    """Deliberately crude plural stripping: consistent matters more than correct."""
    w = word.lower().removesuffix("'s").removesuffix("’s")
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith(("oes", "ses", "xes", "ches", "shes")):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def content_stems(text: str) -> list[str]:
    return [stem(w) for w in words(text) if w.lower() not in _STOPWORDS]
