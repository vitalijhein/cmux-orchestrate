"""Shared pytest fixtures for the orch test suite."""

import pytest


@pytest.fixture(autouse=True)
def _clean_orch_env(monkeypatch):
    """No test may depend on an orch env var leaking from the runner's shell.

    Clears the four session-scoped orch vars before every test so store /
    routing / lanes / job-api resolution starts from a known-empty environment;
    tests that need them set do so explicitly via monkeypatch (which overrides
    this clear)."""
    for var in ("ORCH_STORE", "ORCH_LANE", "CMUX_LANES", "ORCH_JOB_API"):
        monkeypatch.delenv(var, raising=False)
