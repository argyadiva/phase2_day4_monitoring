from copy import deepcopy
from types import SimpleNamespace as NS
import json

import pytest
from pydantic import ValidationError

from solution.instrumentation import publish
from src.agent import run_agent
from src.common import LabError, Settings
from src.judge import Judgment, judge_payload, judge_saved, load_rubric, validate_human
from src.telemetry import attach_score

CONFIG = Settings(api_key="test", agent_model="agent", judge_model="judge",
                  opik_api_key="test", workspace="class", project="northstar-v4")


class Model:
    def __init__(self, result=None, fail=False):
        self.result, self.fail, self.calls = result, fail, []
        self.responses = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise PermissionError("provider payload must not be logged")
        return NS(output_text="Standard delivery takes 3–5 business days from carrier acceptance.",
                  usage=NS(input_tokens=10, output_tokens=15))

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise PermissionError("secret provider body")
        return NS(output_parsed=self.result, usage=NS(input_tokens=8, output_tokens=6))


class Opik:
    def __init__(self):
        self.traces, self.spans, self.scores = [], [], []

    def trace(self, **kwargs):
        self.traces.append(kwargs)

    def span(self, **kwargs):
        self.spans.append(kwargs)

    def flush(self, **kwargs):
        return True

    def get_trace_content(self, id):
        return NS(id=id, feedback_scores=[NS(**s) for s in self.scores if s["id"] == id])

    def log_traces_feedback_scores(self, scores, **kwargs):
        self.scores.extend(scores)

    def get_project_url(self, **kwargs):
        return "https://example.test/project"


@pytest.fixture
def run():
    return run_agent("How long and starting when?", "baseline", CONFIG, client=Model())


def good_result():
    return dict(score=2, reason="Both requested details are stated directly.",
                evidence="3–5 business days", needs_human_review=False)


def test_trace_contains_tool_and_llm_with_recorded_timing(run):
    from uuid import UUID
    assert UUID(run["trace_id"]).version == 7
    assert all(UUID(s["id"]).version == 7 for s in run["spans"])
    client = Opik()
    receipt = publish(run, CONFIG, client)
    assert receipt["verified"]
    assert len(client.traces) == 1 and len(client.spans) == 2
    assert {s["name"] for s in client.spans} == {"lookup_delivery_policy", "generate_answer"}
    assert all(s["trace_id"] == run["trace_id"] for s in client.spans)
    assert client.traces[0]["start_time"] <= client.spans[0]["start_time"]
    assert client.spans[-1]["end_time"] <= client.traces[0]["end_time"]
    assert client.spans[-1]["usage"] == run["usage"]


def test_publish_does_not_change_saved_agent_response(run):
    class Down(Opik):
        def trace(self, **kwargs):
            raise ConnectionError("secret")
    before = deepcopy(run)
    receipt = publish(run, CONFIG, Down())
    assert receipt["status"] == "UNVERIFIED" and not receipt["verified"]
    assert "secret" not in json.dumps(receipt) and run == before


def test_successful_flush_does_not_prove_ingestion(run, monkeypatch):
    monkeypatch.setattr("solution.instrumentation.verify_trace", lambda *a: False)
    assert not publish(run, CONFIG, Opik())["verified"]


def test_judge_reads_only_saved_output_and_no_human_label(run):
    run["human_score"] = 0
    client = Model(good_result())
    result = judge_saved(run, CONFIG, client)
    assert result["status"] == "scored"
    assert result["usage"]["input_tokens"] == 8
    payload = json.loads(client.calls[0]["input"])
    assert set(payload) == {"rubric", "question", "response"}
    assert "human_score" not in payload
    assert "policy" not in payload
    assert len(client.calls) == 1  # no agent call during scoring


@pytest.mark.parametrize("score", [-1, 3, 1.5, True, "2"])
def test_judgment_rejects_invalid_scores(score):
    with pytest.raises(ValidationError):
        Judgment(**{**good_result(), "score": score})


@pytest.mark.parametrize("result", [None, {}, {**good_result(), "evidence": "invented quote"},
                                   {**good_result(), "needs_human_review": "false"}])
def test_malformed_or_refused_judge_is_unscored(run, result):
    judgment = judge_saved(run, CONFIG, Model(result))
    assert judgment["status"] == "unscored" and judgment["result"] is None


def test_denied_judge_preserves_response_and_hides_payload(run):
    before = deepcopy(run)
    result = judge_saved(run, CONFIG, Model(fail=True))
    assert result["status"] == "unscored" and run == before
    assert result["error_type"] == "PermissionError" and "secret" not in json.dumps(result)


def test_missing_judge_configuration_is_unscored(run):
    assert judge_saved(run, Settings())["status"] == "unscored"


def test_failed_agent_has_evidence_but_cannot_be_judged():
    run = run_agent("Question", "baseline", CONFIG, Model(fail=True))
    assert run["status"] == "error" and len(run["spans"]) == 2
    model = Model(good_result())
    result = judge_saved(run, CONFIG, model)
    assert result["status"] == "unscored" and not model.calls
    assert "provider payload" not in json.dumps(run)


def test_feedback_attached_to_original_agent_trace_only(run):
    client = Opik()
    receipt = publish(run, CONFIG, client)
    judgment = judge_saved(run, CONFIG, Model(good_result()))
    result = attach_score(run, judgment, receipt, CONFIG, client)
    assert result["verified"]
    assert client.scores == [{"id": run["trace_id"], "name": "response_clarity",
                              "value": 2, "reason": good_result()["reason"]}]
    assert len(client.traces) == 1


@pytest.mark.parametrize("change", ["wrong_run", "unscored", "wrong_project", "unverified"])
def test_feedback_refuses_unlinked_or_unverified_evidence(run, change):
    receipt = publish(run, CONFIG, Opik())
    judgment = judge_saved(run, CONFIG, Model(good_result()))
    if change == "wrong_run":
        judgment["run_id"] = "another-run"
    elif change == "unscored":
        judgment["status"] = "unscored"
    elif change == "wrong_project":
        receipt["project"] = "other-project"
    else:
        receipt["verified"] = False
    with pytest.raises(LabError):
        attach_score(run, judgment, receipt, CONFIG, Opik())


def test_feedback_flush_without_score_readback_remains_unverified(run, monkeypatch):
    client = Opik()
    receipt = publish(run, CONFIG, client)
    judgment = judge_saved(run, CONFIG, Model(good_result()))
    monkeypatch.setattr("src.telemetry.verify_trace", lambda *a: False)
    assert not attach_score(run, judgment, receipt, CONFIG, client)["verified"]


@pytest.mark.parametrize("human", [{}, {"run_id": "wrong", "score": 2, "reason": "Clear answer"},
                                    {"score": True, "reason": "Clear answer"},
                                    {"score": 2, "reason": ""}])
def test_independent_review_must_match_run_and_be_complete(run, human):
    with pytest.raises(LabError):
        validate_human(human, run)


def test_rubric_has_all_three_levels_and_named_dimension():
    rubric = load_rubric()
    assert rubric["criterion"] == "response_clarity"
    assert set(rubric["levels"]) == {"0", "1", "2"}


@pytest.mark.parametrize("bad", [{"version": "x", "criterion": "response_clarity", "levels": {}},
                                {"version": "", "criterion": "response_clarity", "levels": {}}])
def test_invalid_rubric_is_rejected(monkeypatch, bad):
    monkeypatch.setattr("src.judge.read", lambda _: bad)
    with pytest.raises(LabError):
        load_rubric()


def test_empty_question_rejected_before_model():
    with pytest.raises(LabError):
        run_agent("  ", "baseline", CONFIG, Model())


def test_cli_saves_human_snapshot_before_judge(run, monkeypatch):
    import src.lab as lab
    from argparse import Namespace
    from pathlib import Path
    events = []
    human = {"run_id": run["run_id"], "score": 1, "reason": "My independent rationale"}
    monkeypatch.setattr(lab, "settings", lambda: CONFIG)
    monkeypatch.setattr(lab, "read", lambda p: run if p == "run" else human)
    def save(folder, value):
        events.append(folder)
        return Path(f"{folder}.json")
    def judge(*args):
        assert events == ["human-snapshots"]
        events.append("judge-call")
        return {"status": "unscored"}
    monkeypatch.setattr(lab, "save", save)
    monkeypatch.setattr(lab, "judge_saved", judge)
    assert lab.execute(Namespace(command="judge", run="run", human="human")) == 1
    assert events == ["human-snapshots", "judge-call", "judgments"]


def test_cli_saves_agent_before_telemetry(run, monkeypatch):
    import src.lab as lab
    from argparse import Namespace
    from pathlib import Path
    events = []
    monkeypatch.setattr(lab, "settings", lambda: CONFIG)
    monkeypatch.setattr(lab, "run_agent", lambda *a: run)
    monkeypatch.setattr(lab, "save", lambda folder, value: events.append(folder) or Path("artifact.json"))
    def publish(*args):
        assert events == ["runs"]
        events.append("upload")
        return {"verified": False}
    monkeypatch.setattr(lab, "publish", publish)
    assert lab.execute(Namespace(command="run", question="Q", version="baseline", trace=True, reference=False)) == 1
    assert events == ["runs", "upload", "receipts"]


def test_prepared_examples_cannot_be_published():
    from src.lab import publish
    with pytest.raises(LabError):
        publish({"origin": "prepared-example"}, reference=True)


def test_score_upload_failure_is_explicit_and_keeps_judgment(run):
    class Down(Opik):
        def log_traces_feedback_scores(self, *a, **k):
            raise ConnectionError("secret")
    receipt = publish(run, CONFIG, Opik())
    judgment = judge_saved(run, CONFIG, Model(good_result()))
    before = deepcopy(judgment)
    result = attach_score(run, judgment, receipt, CONFIG, Down())
    assert not result["verified"] and judgment == before
    assert "secret" not in json.dumps(result)


def test_compare_rejects_changed_workload(monkeypatch):
    from src import lab
    from argparse import Namespace
    monkeypatch.setattr(lab, "read", lambda path: {"items": [{"id": "a", "question": path}]})
    with pytest.raises(LabError):
        lab.execute(Namespace(command="compare", before="original", after="changed"))


def test_batch_labels_validated_before_judge_call(run, monkeypatch):
    from src import lab
    from argparse import Namespace
    values = {"batch": {"items": [{"run": "run.json"}]}, "labels": [{"run_id": run["run_id"], "score": None, "reason": ""}]}
    monkeypatch.setattr(lab, "read", lambda p: values.get(str(p), run))
    monkeypatch.setattr(lab, "judge_saved", lambda *a: pytest.fail("Must validate all human labels first"))
    with pytest.raises(LabError):
        lab.execute(Namespace(command="judge-batch", batch="batch", human="labels"))


def test_cli_unicode_json_survives_windows_code_page():
    import os
    import subprocess
    import sys
    result = subprocess.run(
        [sys.executable, "-c", "from src.lab import output; output({'text': 'window \\u2014 carrier'})"],
        env={**os.environ, "PYTHONIOENCODING": "cp1252"}, capture_output=True,
    )
    assert result.returncode == 0
    assert json.loads(result.stdout.decode("utf-8"))["text"] == "window — carrier"
