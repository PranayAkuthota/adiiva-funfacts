import pytest

from pipeline.filters import fk_grade, is_duplicate, prefilter
from pipeline.input_gate import check_topic
from pipeline.numbers import numbers_in


@pytest.mark.parametrize("topic", ["guns", "Vodka", "cocaine", "suicide", "SEX"])
def test_gate_blocks(topic):
    assert not check_topic(topic).allowed


@pytest.mark.parametrize("topic", ["octopus", "Sussex", "swordfish", "water guns", "shooting stars"])
def test_gate_allows(topic):
    assert check_topic(topic).allowed


def check(fact, evidence="Octopuses have three hearts.", seen=()):
    return prefilter(fact, evidence, ["octopus"], seen)


def test_valid_example_passes():
    assert check("Octopuses have three hearts.") == {}
    assert fk_grade("Octopuses have three hearts.", ["octopus"]) < 2


@pytest.mark.parametrize("fact,failed", [
    ("They have three of them.", "clear_on_own"),
    ("Octopuses have three hearts. Wow.", "clear_on_own"),
    ("Octopus " + "very " * 30 + "old.", "clear_on_own"),
    ("Octopus physiology demonstrates extraordinary cardiovascular specialisation.", "fits_age"),
    ("Octopuses have nine hearts.", "true"),
])
def test_rejections(fact, failed):
    assert failed in check(fact)


def test_grade_cap_is_a_backstop():
    fact = "Some dinosaurs had feathers like modern birds in prehistoric times."
    assert 6.5 < fk_grade(fact, ["dinosaur"]) <= 9.0
    assert "fits_age" not in prefilter(fact, fact, ["dinosaur"], [])


def test_numbers():
    assert numbers_in("twenty-five, 2 million and 1,200") == {25.0, 2_000_000.0, 1200.0}
    assert numbers_in("one of the best") == set()


def test_duplicates():
    assert is_duplicate("Octopus hearts: three of them.", ["Octopuses have three hearts."])
    assert not is_duplicate("Octopuses have eight arms.", ["Octopuses have three hearts."])
    assert "new" in check("Octopuses have three hearts.", seen=["Octopuses have three hearts."])


@pytest.mark.parametrize("fact,topic", [
    ("Octopuses have three hearts.", "octopus"),
    ("Some mushrooms are poisonous to eat.", "mushroom"),
    ("A day on Venus is longer than its year.", "Venus"),
    ("Plants make their own food from sunlight.", "plants"),
    ("Wombats make cube-shaped poo.", "wombat"),
    ("Many Hindus pray to Ganesha before starting something new.", "Ganesha"),
])
def test_brief_passing_examples_survive_prefilter(fact, topic):
    assert prefilter(fact, fact, [topic], []) == {}
