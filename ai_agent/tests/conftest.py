import pytest

from semantic.tests.conftest import gold_con  # noqa: F401 - fixture Gold built by make semantic-check


@pytest.fixture(autouse=True)
def _log_to_tmp(tmp_path, monkeypatch):
    """Tests never write the agent's event log inside the repository."""
    monkeypatch.setenv("AGENT_LOG", str(tmp_path / "events.jsonl"))


@pytest.fixture(autouse=True)
def _one_model(monkeypatch):
    """One model unless a test sets a fallback list; tests never depend on the user's .env."""
    monkeypatch.setenv("GROQ_MODEL", "test-model")
