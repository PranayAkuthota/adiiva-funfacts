import json

import pytest

from pipeline.llm_client import cost_usd
from pipeline.run import run_topic

from .fakes import groq_reply, grounder, llm

GOOD = "An octopus has three hearts."


def verdict(**over):
    base = dict(id=1, true=True, safe=True, imitable_danger=False, fun=9, fits_age=True,
                clear_on_own=True, neutral=True, new=True, age_band="6-8",
                safety_tier="strict", why="")
    return {**base, **over}


def handler_for(verdicts):
    def handler(request):
        body = json.loads(request.content)
        if "You write fun facts" in body["messages"][0]["content"]:
            return groq_reply({"facts": [{"fact": GOOD, "evidence_id": "e1_1"},
                                         {"fact": "It has blue blood.", "evidence_id": "e1_1"}]})
        return groq_reply({"verdicts": verdicts})
    return handler


def test_end_to_end_cost_accounting(tmp_path):
    result = run_topic("octopus", llm(handler_for([verdict()])), grounder(), tmp_path)
    assert result["kept"] == 1 and result["rejected"] == 1
    expected = cost_usd("openai/gpt-oss-20b", 1000, 500) + cost_usd("openai/gpt-oss-120b", 1000, 500)
    assert result["total_cost_usd"] == pytest.approx(expected)
    assert sum(r["cost_usd"] for r in result["facts"]) == pytest.approx(expected)
    assert result["models"]["independent_verifier"]
    lines = (tmp_path / "octopus.jsonl").read_text().splitlines()
    assert [json.loads(line)["status"] for line in lines] == ["kept", "rejected"]
    # A rerun must not reject its own earlier facts as duplicates.
    assert run_topic("octopus", llm(handler_for([verdict()])), grounder(), tmp_path)["kept"] == 1


@pytest.mark.parametrize("verdicts", [[], [verdict(imitable_danger=True)], [verdict(fun=3)]])
def test_fails_closed(tmp_path, verdicts):
    assert run_topic("octopus", llm(handler_for(verdicts)), grounder(), tmp_path)["kept"] == 0


def test_unsafe_topic_costs_nothing(tmp_path):
    def explode(_):
        raise AssertionError("no network call expected")
    result = run_topic("vodka", llm(explode), grounder(), tmp_path)
    assert result["status"] == "rejected_topic" and result["total_cost_usd"] == 0


def test_billed_but_invalid_response_is_counted(tmp_path):
    result = run_topic("octopus", llm(lambda _: groq_reply({"wrong": 1})), grounder(), tmp_path)
    assert result["status"] == "error" and result["total_cost_usd"] > 0
