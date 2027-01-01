import httpx
import pytest

from pipeline.grounding import WikipediaGrounder
from pipeline.run import run_topic

from .fakes import grounder, llm, wiki_handler


def test_octopus():
    g = grounder().ground("the octopus")
    assert [s.title for s in g.senses] == ["Octopus"]
    assert not g.ambiguous and g.evidence


def test_mercury_has_named_senses():
    g = grounder().ground("Mercury")
    assert g.ambiguous
    assert {s.label for s in g.senses} == {"planet", "element", "mythology"}
    assert all(s.sense_words for s in g.senses)


def test_godzilla_is_fiction():
    assert grounder().ground("godzilla").senses[0].fictional


def test_unknown_topic_is_empty():
    assert grounder().ground("qzxv blorp").senses == []


@pytest.mark.parametrize("response", [
    {}, {"query": None}, {"query": {"pages": []}},
    {"query": {"pages": [None, {}], "searchinfo": None, "search": [None, {}, {"title": 3}]}},
    {"query": {"pages": [{"title": "Plumstead Marshes", "extract": "Sparse."}]}},
    {"query": {"pages": [{"title": "Plumstead Marshes", "fullurl": "https://example.org",
                          "pageprops": None, "extract": None}]}},
])
def test_sparse_wikipedia_returns_no_grounding(response, tmp_path):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=response))
    client = llm(lambda request: pytest.fail("no LLM calls without grounding"))
    with httpx.Client(transport=transport) as http:
        result = run_topic("Plumstead Marshes", client, WikipediaGrounder(http), tmp_path)
    assert result["status"] == "no_grounding"
    assert not result["calls"] and not result["facts"]


def test_sparse_disambiguation_preserves_valid_senses():
    def handler(request):
        prop = request.url.params.get("prop")
        if prop == "links":
            links = [{}, None, {"title": "Mercury (planet)"}]
            return httpx.Response(200, json={"query": {"pages": [{"links": links}]}})
        if prop == "pageviews":
            return httpx.Response(200, json={"query": {"pages": [{"pageviews": None}]}})
        return wiki_handler(request)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        result = WikipediaGrounder(http).ground("Mercury")
    assert [s.label for s in result.senses] == ["planet"]
