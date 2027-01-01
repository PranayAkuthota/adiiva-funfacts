"""Keep local provider preferences out of offline tests."""
import pytest


@pytest.fixture(autouse=True)
def isolate_models(monkeypatch):
    for name in ("GENERATOR_MODELS", "VERIFIER_MODELS", "BENCHMARK_MODELS"):
        monkeypatch.delenv(name, raising=False)
