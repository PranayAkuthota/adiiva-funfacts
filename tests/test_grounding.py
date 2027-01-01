from .fakes import grounder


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
