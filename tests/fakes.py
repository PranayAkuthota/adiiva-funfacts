"""Offline stand-ins for Wikipedia and the LLM providers."""
import json

import httpx

from pipeline.grounding import WikipediaGrounder
from pipeline.llm_client import LLMClient


def _article(title, description, lead):
    body = lead + " " + " ".join(f"{title} detail number {n} is described here at length." for n in range(8))
    return {"title": title, "description": description, "extract": body,
            "fullurl": "https://en.wikipedia.org/wiki/" + title.replace(" ", "_")}


PAGES = {
    "octopus": _article("Octopus", "Order of molluscs",
                        "An octopus has three hearts and blue blood. Octopuses can change colour to hide."),
    "Godzilla": _article("Godzilla", "Fictional monster",
                         "Godzilla is a fictional monster that first appeared in a 1954 Japanese film."),
    "Mercury": {"title": "Mercury", "pageprops": {"disambiguation": ""}, "extract": "Mercury may refer to:",
                "fullurl": "https://en.wikipedia.org/wiki/Mercury"},
    "Mercury (planet)": _article("Mercury (planet)", "First planet", "Mercury is the smallest planet."),
    "Mercury (element)": _article("Mercury (element)", "Chemical element", "Mercury is a liquid metal."),
    "Mercury (mythology)": _article("Mercury (mythology)", "Roman god", "Mercury is a Roman god of travellers."),
}


def wiki_handler(request: httpx.Request) -> httpx.Response:
    p = request.url.params
    if p.get("list") == "search":
        return httpx.Response(200, json={"query": {"search": []}})
    if p.get("prop") == "links":
        links = [{"title": t} for t in PAGES if "(" in t] + [{"title": "Mercury (film)"}]
        return httpx.Response(200, json={"query": {"pages": [{"links": links}]}})
    if p.get("prop") == "pageviews":
        pages = [{"title": t, "pageviews": {"d": 10}} for t in p["titles"].split("|")]
        return httpx.Response(200, json={"query": {"pages": pages}})
    title = p["titles"]
    page = PAGES.get(title) or PAGES.get(title.lower()) or PAGES.get(title.capitalize())
    return httpx.Response(200, json={"query": {"pages": [page or {"title": title, "missing": True}]}})


def grounder() -> WikipediaGrounder:
    return WikipediaGrounder(httpx.Client(transport=httpx.MockTransport(wiki_handler)))


def groq_reply(data, prompt=1000, completion=500) -> httpx.Response:
    return httpx.Response(200, json={
        "choices": [{"message": {"content": json.dumps(data)}}],
        "usage": {"prompt_tokens": prompt, "completion_tokens": completion}})


def llm(handler) -> LLMClient:
    return LLMClient(keys={"groq": "test"}, sleep=lambda _: None,
                     http=httpx.Client(transport=httpx.MockTransport(handler)))
