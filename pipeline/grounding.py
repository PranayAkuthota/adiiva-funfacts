"""Free factual grounding from Wikipedia via the MediaWiki Action API."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

import httpx

from .text import sentences

API_URL = "https://en.wikipedia.org/w/api.php"
MAX_SENSES = 3
MAX_SENTENCES = 36          # shared across senses; bounds input tokens
MIN_EVIDENCE_CHARS = 300    # below this, return no facts rather than pad
_SKIP_QUALIFIERS = re.compile(
    r"album|song|film|band|series|video game|magazine|newspaper|company|brand|software|"
    r"ship|missile|rocket|comics|opera|novel|EP\b", re.I)
_SKIP_SECTIONS = {"references", "external links", "see also", "notes", "further reading",
                  "bibliography", "citations", "sources", "gallery"}
_INTERESTING = re.compile(
    r"\d|\b(only|largest|smallest|fastest|slowest|longest|tallest|oldest|first|most|"
    r"unlike|can|able|more than|times)\b", re.I)


@dataclass
class Evidence:
    id: str
    text: str
    url: str
    sense: str


@dataclass
class Sense:
    title: str
    label: str
    description: str
    url: str
    living_person: bool = False
    fictional: bool = False
    sense_words: list[str] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)


@dataclass
class Grounding:
    query: str
    senses: list[Sense] = field(default_factory=list)
    ambiguous: bool = False
    note: str | None = None

    @property
    def evidence(self) -> dict[str, Evidence]:
        return {e.id: e for s in self.senses for e in s.evidence}

    @property
    def names(self) -> list[str]:
        return [self.query, *(re.sub(r" \(.*\)$", "", s.title) for s in self.senses)]


def sense_words_for(title: str) -> list[str]:
    match = re.search(r"\((.+)\)$", title)
    if not match or not match.group(1).strip():
        return []
    qualifier = match.group(1).lower()
    synonyms = {"mythology": ["god", "goddess", "myth", "roman", "greek"],
                "element": ["element", "metal", "liquid"]}
    return synonyms.get(qualifier, [qualifier.split()[-1]])


def select_sentences(extract: str, limit: int) -> list[str]:
    """Lead sentences, then body sentences likely to hold surprising facts.
    Deterministic, so reruns see identical evidence."""
    blocks = re.split(r"^(={2,})\s*(.*?)\s*\1\s*$", extract, flags=re.M)
    lead, body = blocks[0], []
    for heading, content in zip(blocks[2::3], blocks[3::3]):
        if heading.lower() not in _SKIP_SECTIONS:
            body.extend(content.split("\n"))

    def usable(chunks: list[str]) -> list[str]:
        return [s for c in chunks for s in sentences(c) if 30 <= len(s) <= 320 and s[-1] in ".!?"]

    head = usable(lead.split("\n"))[: max(4, limit // 3)]
    rest = usable(body)
    ranked = sorted(range(len(rest)), key=lambda i: (-len(_INTERESTING.findall(rest[i])), i))
    picked = sorted(ranked[: limit - len(head)])
    return (head + [rest[i] for i in picked])[:limit]


def _mapping(value) -> dict:
    return value if isinstance(value, dict) else {}


def _records(value) -> list[dict]:
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _pages(data: dict) -> list[dict]:
    return _records(_mapping(data.get("query")).get("pages"))


class WikipediaGrounder:
    def __init__(self, client: httpx.Client | None = None):
        agent = os.getenv("WIKI_USER_AGENT", "adiiva-funfacts/0.1")
        self.client = client or httpx.Client(timeout=10, headers={"User-Agent": agent})

    def _query(self, **params) -> dict:
        base = {"action": "query", "format": "json", "formatversion": "2"}
        response = self.client.get(API_URL, params={**base, **params})
        response.raise_for_status()
        return _mapping(response.json())

    def _page(self, title: str) -> dict | None:
        data = self._query(
            titles=title, redirects="1", prop="extracts|categories|pageprops|description|info",
            explaintext="1", exsectionformat="wiki", inprop="url",
            clcategories="Category:Living people")
        pages = _pages(data)
        if not pages or pages[0].get("missing") or pages[0].get("invalid"):
            return None
        page = pages[0]
        if not isinstance(page.get("title"), str) or not page["title"].strip():
            return None
        return page

    def _correct_spelling(self, topic: str) -> str | None:
        data = self._query(list="search", srsearch=topic, srlimit="3", srinfo="suggestion")
        query = _mapping(data.get("query"))
        candidates = [_mapping(query.get("searchinfo")).get("suggestion"),
                      *(r.get("title") for r in _records(query.get("search")))]
        for candidate in candidates:
            if not isinstance(candidate, str) or not candidate.strip():
                continue
            if SequenceMatcher(None, topic.lower(), candidate.lower()).ratio() >= 0.75:
                return candidate
        return None

    def _sense_titles(self, page_title: str) -> list[str]:
        """'Title (qualifier)' links from a disambiguation page, by pageviews."""
        base = re.sub(r" \(disambiguation\)$", "", page_title)
        links = self._query(titles=page_title, prop="links", plnamespace="0", pllimit="500")
        pattern = re.compile(rf"^{re.escape(base)} \((.+)\)$", re.I)
        titles = [
            title for page in _pages(links) for link in _records(page.get("links"))
            if isinstance(title := link.get("title"), str)
            and (m := pattern.match(title)) and not _SKIP_QUALIFIERS.search(m.group(1))
        ][:50]
        if not titles:
            return []
        views: dict[str, int] = {t: 0 for t in titles}
        cursor: dict[str, str] = {}
        for _ in range(5):
            data = self._query(titles="|".join(titles), prop="pageviews", pvipdays="30", **cursor)
            for page in _pages(data):
                title = page.get("title")
                if isinstance(title, str) and title in views:
                    counts = _mapping(page.get("pageviews")).values()
                    views[title] = sum(v for v in counts if isinstance(v, int))
            if not (cursor := _mapping(data.get("continue"))):
                break
        return sorted(titles, key=lambda t: (-views.get(t, 0), t))[:MAX_SENSES]

    def _to_sense(self, page: dict, index: int, limit: int) -> Sense:
        title, url = page["title"], page["fullurl"]
        description = page.get("description")
        if not isinstance(description, str):
            description = ""
        extract = page["extract"]
        label = re.search(r"\((.+)\)$", title)
        opening = f"{description} {extract[:250]}".lower()
        sense = Sense(
            title=title, url=url, description=description,
            label=label.group(1) if label else title,
            living_person=bool(page.get("categories")),
            fictional=bool(re.search(r"\b(fictional|kaiju|cartoon character)\b", opening)),
        )
        sense.evidence = [
            Evidence(f"e{index}_{n}", s, url, sense.label)
            for n, s in enumerate(select_sentences(extract, limit), 1)
        ]
        return sense

    def ground(self, topic: str) -> Grounding:
        result = Grounding(query=topic)
        cleaned = re.sub(r"^(the|a|an)\s+", "", " ".join(topic.split()), flags=re.I)
        page = self._page(cleaned) if cleaned else None
        if page is None and cleaned and (fixed := self._correct_spelling(cleaned)):
            page = self._page(fixed)
            result.note = f"matched '{topic}' to '{fixed}'"
        if page is None:
            result.note = "no Wikipedia article found"
            return result

        pages = [page]
        if "disambiguation" in _mapping(page.get("pageprops")):
            result.ambiguous = True
            pages = [p for t in self._sense_titles(page["title"]) if (p := self._page(t))]
        # Only articles with both text and an auditable source can supply evidence.
        pages = [p for p in pages if all(isinstance(p.get(k), str) and p[k].strip()
                                         for k in ("extract", "fullurl"))]
        if pages:
            limit = MAX_SENTENCES // len(pages)
            result.senses = [self._to_sense(p, i, limit) for i, p in enumerate(pages, 1)]
        if result.ambiguous:
            for sense in result.senses:
                sense.sense_words = sense_words_for(sense.title)
        if sum(len(e.text) for e in result.evidence.values()) < MIN_EVIDENCE_CHARS:
            result.senses = []
            result.note = "not enough reliable grounding"
        return result
