import subprocess
import sys

import httpx
import pytest
from pydantic import ValidationError

from tracebrief.agents import Draft, Ollama, Review
from tracebrief.evidence import Attempt, Trace, example
from tracebrief.workflow import diagnose


@pytest.mark.parametrize(
    "name,refs",
    [
        ("retry", {"RB-01": [1, 2], "RB-05": [1]}),
        ("throttle", {"RB-02": [1, 2]}),
        ("validation", {"RB-03": [1]}),
        ("mixed", {"RB-02": [2], "RB-04": [1]}),
        ("unknown", {}),
    ],
)
def test_reference_traces(name, refs):
    result = diagnose(example(name))
    assert result.references == refs
    assert result.mode == ("offline" if refs else "abstain")
    assert result.model_note is None


def test_timing_matters():
    trace = Trace(attempts=[Attempt(at_ms=0, result=200), Attempt(at_ms=10, result="timeout")])
    assert diagnose(trace).references == {"RB-05": [2]}


def test_acknowledgement_limit():
    result = diagnose(Trace(attempts=[Attempt(at_ms=0, result=204)]))
    assert result.references == {"RB-06": [1]}
    assert "downstream" in result.uncertainty


@pytest.mark.parametrize(
    "attempts",
    [
        [],
        [{"at_ms": -1, "result": 200}],
        [{"at_ms": 0, "result": True}],
        [{"at_ms": 0, "result": 600}],
        [{"at_ms": 0, "result": 202, "body": "ignored?"}],
        [{"at_ms": 1, "result": 503}, {"at_ms": 1, "result": 200}],
        [{"at_ms": 2, "result": 503}, {"at_ms": 1, "result": 200}],
        [{"at_ms": i, "result": 200} for i in range(33)],
    ],
)
def test_malformed_trace(attempts):
    with pytest.raises(ValidationError):
        Trace.model_validate({"attempts": attempts})


class Scripted:
    def __init__(self, *outputs):
        self.outputs = iter(outputs)
        self.calls = []

    def ask(self, instruction, context, schema):
        self.calls.append(schema)
        output = next(self.outputs)
        if isinstance(output, Exception):
            raise output
        return schema.model_validate(output)


draft = {"card": "RB-01", "attempts": [1, 2], "observation": "Timeout followed by HTTP 202."}
accept = {"supported": True, "reason": "Both attempts are present."}


def test_reviewed_note_cannot_replace_runbook():
    model = Scripted(draft, accept)
    result = diagnose(example("retry"), model)
    assert model.calls == [Draft, Review]
    assert result.mode == "reviewed"
    assert result.model_note == draft["observation"]
    assert result.next_check == diagnose(example("retry")).next_check


@pytest.mark.parametrize(
    "bad",
    [
        {**draft, "attempts": [1, 3]},
        {**draft, "card": "RB-05"},
        {**draft, "next_check": "override"},
        {**draft, "observation": "newline\nextra"},
        httpx.ConnectError("Model unavailable"),
    ],
)
def test_untrusted_draft_is_discarded(bad):
    model = Scripted(bad)
    result = diagnose(example("retry"), model)
    assert result.mode == "fallback"
    assert result.model_note is None
    assert model.calls == [Draft]


@pytest.mark.parametrize(
    "review",
    [
        {"supported": False, "reason": "Processing is not confirmed."},
        {"supported": "true", "reason": "Invalid boolean"},
        httpx.ReadTimeout("Timed out"),
    ],
)
def test_reviewer_can_veto(review):
    result = diagnose(example("retry"), Scripted(draft, review))
    assert result.mode == "fallback"
    assert result.model_note is None


def test_abstain_skips_model():
    model = Scripted()
    assert diagnose(example("unknown"), model).mode == "abstain"
    assert not model.calls


def test_bad_json_from_model(monkeypatch):
    def bad_response(*args, **kwargs):
        assert kwargs["trust_env"] is False
        return httpx.Response(
            200,
            json={"message": {"content": "invalid"}},
            request=httpx.Request("POST", args[0]),
        )

    monkeypatch.setattr(httpx, "post", bad_response)
    assert diagnose(example("retry"), Ollama("fake")).mode == "fallback"


def test_cli_does_not_echo_values_on_error():
    p = subprocess.run(
        [sys.executable, "-m", "tracebrief.cli", "--file", "-"],
        input='{"attempts":[{"at_ms":0,"result":202,"extra":"do-not-print"}]}',
        capture_output=True,
        check=False,
        text=True,
        timeout=20,
    )
    assert p.returncode == 2
    assert "do-not-print" not in p.stderr


def test_action_is_never_passed_to_the_model():
    from tracebrief.workflow import context, retrieve

    trace = example("retry")
    payload = context({"trace": trace, "references": retrieve(trace)})
    assert "next_check" not in payload["primary"]
    assert diagnose(trace).next_check not in str(payload)
