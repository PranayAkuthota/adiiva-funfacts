import hashlib
import json

import pytest

from catalogue.seed import seed
from catalogue.store import Catalogue, fact_id
from pipeline.run import run_topic

from .fakes import groq_reply, grounder, llm
from .test_pipeline import verdict


def fact(topic, text, **over):
    return {"topic": topic, "fact": text, "status": "kept", "sense": None, "fun_score": 8,
            "age_band": "6-8", "safety_tier": "strict", **over}


@pytest.fixture
def cat(tmp_path):
    c = Catalogue(str(tmp_path / "c.db"))
    for row in (fact("octopus", "An octopus has three hearts."), fact("volcano", "Volcanoes can make new islands."),
                fact("cattle", "Cattle have four stomach parts."), fact("meteor", "Most meteors are sand sized."),
                fact("Mercury", "Mercury has no moons.", sense="Mercury (planet)"),
                fact("Mercury", "Mercury is a liquid metal.", sense="Mercury (element)", age_band="9-12",
                     safety_tier="standard")):
        assert c.ingest(row)["inserted"]
    return c


@pytest.mark.parametrize("query", ["octopuses", "octpus", "volcanos", "cow", "space rock"])
def test_matching(cat, query):
    assert cat.match(query)


def test_senses_filters_and_no_repeat(cat):
    first = cat.fetch("Mercury", "kid", limit=10)
    assert len(first["senses"]) == 2 and len(first["facts"]) == 1      # strict hides the element
    assert cat.fetch("Mercury", "kid", limit=10)["status"] == "exhausted"
    assert cat.fetch("Mercury", "kid", "9-12", "standard", sense="element")["facts"]


def test_duplicates_and_takedown(cat, tmp_path):
    dup = cat.ingest(fact("octopus", "Octopuses possess 3 hearts."))
    assert not dup["inserted"] and dup["reason"]
    assert cat.pull_fact(dup["fact_id"], "wrong")
    for c in (cat, Catalogue(str(tmp_path / "c.db"))):                # survives restart
        assert not c.match("octopus")
        assert c.audit(dup["fact_id"])["takedown_history"]
        assert not c.ingest(fact("octopus", "An octopus has three hearts."))["inserted"]


def test_verifier_partial_response_falls_back(tmp_path):
    def handler(request):
        body = json.loads(request.content)
        if "You write fun facts" in body["messages"][0]["content"]:
            return groq_reply({"facts": [{"fact": "An octopus has three hearts.", "evidence_id": "e1_1"},
                                         {"fact": "Octopuses can change colour to hide.", "evidence_id": "e1_2"}]})
        ids = [c["id"] for c in json.loads(body["messages"][1]["content"])["candidates"]]
        return groq_reply({"verdicts": [verdict(id=ids[0])]})
    result = run_topic("octopus", llm(handler), grounder(), tmp_path)
    assert result["kept"] == 2
    assert [c["stage"] for c in result["calls"]] == ["generate", "verify", "verify_fallback"]


@pytest.mark.parametrize("variant", [
    "AN OCTOPUS HAS THREE HEARTS.",
    "  An   octopus has\tthree hearts.  ",
    "An octopus has three hearts!",
])
def test_quarantine_variants_on_ingest_and_reseed(tmp_path, variant):
    original = "An octopus has three hearts."
    row = fact("octopus", variant)
    manifest = tmp_path / "quarantine.json"
    manifest.write_text(json.dumps([original]))
    (tmp_path / "octopus.jsonl").write_text(json.dumps(row))

    cat = Catalogue(":memory:")
    cat.reconcile_seeds([], {original})
    assert cat.ingest(row)["reason"] == "audit quarantine"
    assert seed(cat, tmp_path, manifest) == 0
    assert not cat.fetch("octopus", "reader")["facts"]

    # A variant already live before the audit must disappear on reconciliation.
    existing = Catalogue(":memory:")
    assert existing.ingest(row)["inserted"]
    assert seed(existing, tmp_path, manifest) == 0
    assert seed(existing, tmp_path, manifest) == 0
    assert existing.audit(fact_id(original))["status"] == "pulled"
    assert not existing.fetch("octopus", "reader")["facts"]
    assert existing.ingest(row)["reason"] == "audit quarantine"


def test_quarantine_accepts_existing_hash_formats():
    text = "An octopus has three hearts."
    raw = hashlib.sha256(text.encode()).hexdigest()
    canonical = hashlib.sha256(b"an octopus has three hearts").hexdigest()
    cat = Catalogue(":memory:")
    for key in (raw, raw[:16], canonical, fact_id(text)):
        cat.reconcile_seeds([], {key})
        assert cat.ingest(fact("octopus", text))["reason"] == "audit quarantine"


def test_store_validates_trimmed_pull_reason(cat):
    fid = next(iter(cat.match("octopus")))
    for invalid in ("   ", " ab ", "a" * 501):
        with pytest.raises(ValueError):
            cat.pull_fact(fid, invalid)
    assert cat.pull_fact(fid, "  inaccurate  ")
    assert cat.audit(fid)["pulled_reason"] == "inaccurate"
