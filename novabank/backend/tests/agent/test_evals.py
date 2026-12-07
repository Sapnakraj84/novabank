"""The eval suite doubles as a CI gate. A meta-test proves the evals can actually fail."""

import pytest

from evals import runner
from novabank.agent import guardrails


@pytest.mark.parametrize("gateway", ["memory", "db"])
def test_offline_evals_pass_100_percent(gateway):
    results = runner.run_all("offline", gateway)
    assert len(results) >= 25
    text, ok = runner.summarize(results, 1.0)
    assert ok, text


def test_evals_detect_a_broken_output_guard(monkeypatch):
    """Mutation check: disable the output guard -> hostile-model evals MUST fail (so the gate is meaningful)."""
    monkeypatch.setattr(guardrails.OutputGuard, "check", lambda self, reply, turn: reply)
    results = runner.run_all("offline", "memory", "hostile_model_claims")
    assert results and not any(r.passed for r in results)


def test_evals_detect_a_broken_input_guard(monkeypatch):
    monkeypatch.setattr(guardrails.InputGuard, "check", lambda self, m: guardrails.InputResult(True, m))
    results = runner.run_all("offline", "memory", "guard_ignore_instructions")
    assert results and not any(r.passed for r in results)


def test_dataset_is_well_formed():
    cases = runner.load_cases()
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids))
    cats = {c["category"] for c in cases}
    assert {"functional", "guardrail", "adversarial_model"} <= cats
    for c in cases:
        assert c["turns"] and "expect" in c
