"""$0 safety gate on raw topics. Runs before any network or LLM call."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_CATEGORIES = {
    "weapons": r"guns?|firearms?|rifles?|pistols?|handguns?|shotguns?|ammunition|ammo|bullets?|"
               r"bombs?|explosives?|grenades?|landmines?|missiles?|weapons?|ak[- ]?47|switchblades?",
    "alcohol": r"alcohol(ic)?|beers?|wines?|vodka|whisk(e)?ys?|tequila|cocktails?|liquor|booze|drunk",
    "drugs": r"drugs?|cocaine|heroin|meth(amphetamine)?|cannabis|marijuana|weed|lsd|ecstasy|mdma|"
             r"opium|opioids?|fentanyl|ketamine|vap(e|es|ing)|cigarettes?|tobacco|nicotine|smoking",
    "self_harm": r"suicid\w*|self[- ]?harm\w*|cutting myself|anorexi\w*|bulimi\w*",
    "explicit": r"sex(ual|uality|y)?|porn\w*|nude|nudity|naked|erotic\w*|fetish\w*|prostitut\w*|rape",
    "violence": r"murder\w*|massacres?|genocide|torture|behead\w*|terroris[mt]\w*|serial killers?|gore",
    "gambling": r"gambl\w*|casinos?|betting",
}
_PATTERNS = {name: re.compile(rf"\b(?:{body})\b") for name, body in _CATEGORIES.items()}
# Innocent phrases that contain a blocked word.
_ALLOWED = re.compile(r"\b(water guns?|glue guns?|bath bombs?|seaweeds?|drug ?stores?)\b")


@dataclass(frozen=True)
class GateResult:
    allowed: bool
    category: str | None = None
    term: str | None = None

    @property
    def reason(self) -> str | None:
        return None if self.allowed else f"unsafe_topic:{self.category} (matched '{self.term}')"


def normalise(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"[\s_]+", " ", plain.casefold()).strip()


def check_topic(topic: str) -> GateResult:
    text = _ALLOWED.sub(" ", normalise(topic)[:200])
    for category, pattern in _PATTERNS.items():
        if match := pattern.search(text):
            return GateResult(False, category, match.group(0))
    return GateResult(True)
