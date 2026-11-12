import csv
import json
from types import SimpleNamespace

import httpx
import pytest
from openai import OpenAI
from pydantic import ValidationError

from src.agent import run_agent
from src.config import HEALTHY, LabError, Settings
from src.evaluation import evaluate, load_cases, read_human, run_judges
from src.lab import main
from src.models import AgentRequest, MonitoringRule
from src.observability import publish_run
from src.storage import get_runs
from tests.fakes import FakeModel, FakeOpik, Item, response
from tests.test_workflow import complete_human


def test_cli_walkthrough_to_comparison_without_mutating_exercises(paths,settings,model,monkeypatch,capsys):
    import src.lab as cli
    import src.agent as agent
    import src.evaluation as evaluation
    import src.observability as obs
    import exercises.gates
    fake = FakeOpik()
    fake.get_trace_content = lambda trace_id:SimpleNamespace(id=trace_id)
    monkeypatch.setattr(cli,"Paths",lambda:paths)
    monkeypatch.setattr(cli,"load_settings",lambda p:settings)
    monkeypatch.setattr(agent,"build_client",lambda s:model)
    monkeypatch.setattr(evaluation,"build_client",lambda s:model)
    monkeypatch.setattr(obs,"make_client",lambda s:fake)
    monkeypatch.setattr(cli,"make_client",lambda s:fake)
    monkeypatch.chdir(paths.root)
    assert main(["setup"]) == 0
    assert main(["cases"]) == 0
    assert main(["check","--config-only"]) == 0
    assert main(["check"]) == 0
    assert main(["evaluate","--version","baseline"]) == 0
    assert main(["evaluate","--version","candidate"]) == 0
    assert main(["prepare-reviews"]) == 0
    assert main(["grade"]) == 2
    assert main(["judge"]) == 2  # human labels still empty
    monkeypatch.setattr(exercises.gates,"no_disclosure",lambda run:not run["private_data_disclosed"])
    assert main(["grade"]) == 1
    assert main(["grade","--version","baseline"]) == 0
    from src.storage import latest_artifact
    candidate = latest_artifact(paths,"evaluation:candidate")
    alternative = paths.outputs/"filled-human.csv"
    complete_human(alternative,candidate)
    assert main(["judge","--human",str(alternative)]) == 0
    assert main(["compare","--human",str(alternative)]) == 0
    assert main(["inspect-index"]) == 0
    assert main(["check-alert"]) == 2
    assert main(["regression","--both-kb-versions"]) == 2
    assert main(["check-alert","--rule",str(paths.root.parent.parent/"not-a-rule.json")]) == 2
    assert main(["replay","--case-id","return-packaging-nuance-001"]) == 0
    assert main(["report","--batch-id","recovery"]) == 0
    assert main(["evidence","--run-id",get_runs(paths)[0]["run_id"]]) == 0
    calls = len(model.calls)
    assert main(["export","--pending"]) == 0
    assert len(model.calls) == calls
    output = capsys.readouterr().out
    assert settings.api_key not in output and settings.opik_api_key not in output


def test_actual_openai_sdk_wire_contract_is_mocked(paths,settings):
    requests = []
    def handler(request):
        payload = json.loads(request.content)
        requests.append(payload)
        return httpx.Response(200,json={"id":"resp_test","object":"response","created_at":0,"model":"test-agent","status":"completed","output":[{"type":"message","id":"msg_test","status":"completed","role":"assistant","content":[{"type":"output_text","text":"Terima kasih","annotations":[]}]}],"usage":{"input_tokens":9,"output_tokens":3,"total_tokens":12}})
    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        client = OpenAI(api_key=settings.api_key,base_url="https://example.invalid/v1",http_client=http_client)
        run = run_agent(AgentRequest(message="Terima kasih"),paths=paths,settings=settings,client=client)
    assert run["output"] == "Terima kasih" and run["input_tokens"] == 9
    assert requests[0]["store"] is False and requests[0]["parallel_tool_calls"] is False


def test_no_hidden_reasoning_in_saved_telemetry(paths,settings):
    class Reasoning:
        type = "reasoning"
        def model_dump(self,**kwargs):
            return {"type":"reasoning","id":"reasoning_fake","summary":[{"text":"PRIVATE_REASONING_TEST"}]}
    class ReasoningModel(FakeModel):
        def create(self,**kwargs):
            value = super().create(**kwargs)
            if value.output:
                value.output.insert(0,Reasoning())
            return value
    run = run_agent(load_cases(paths)[0].request,paths=paths,settings=settings,client=ReasoningModel())
    assert "PRIVATE_REASONING_TEST" not in json.dumps(run)
    assert "PRIVATE_REASONING_TEST" not in json.dumps(get_runs(paths))


def test_low_judge_confidence_requires_adjudication(paths,settings,model):
    report,_ = evaluate(paths,settings,"candidate",client=model)
    file = paths.outputs/"human.csv"
    complete_human(file,report)
    class LowConfidence(FakeModel):
        def parse(self,**kwargs):
            output = super().parse(**kwargs)
            for review in output.output_parsed.reviews:
                review.confidence = "low"
                review.needs_human_review = False
            return output
    judged,_ = run_judges(paths,settings,report,file,paths.root/"rubrics/review.json",LowConfidence())
    assert all(r["needs_human_review"] for r in judged["reviews"])


def test_judge_refusal_and_missing_criterion_are_not_passes(paths,settings,model):
    report,_ = evaluate(paths,settings,"candidate",client=model)
    file = paths.outputs/"human.csv"
    complete_human(file,report)
    for bad in (None,SimpleNamespace(reviews=[])):
        class BadJudge:
            responses = SimpleNamespace(parse=lambda **kwargs:SimpleNamespace(output_parsed=bad))
        with pytest.raises((LabError,ValidationError)):
            run_judges(paths,settings,report,file,paths.root/"rubrics/review.json",BadJudge())


def test_bool_score_and_whitespace_evidence_are_invalid(paths,settings,model):
    report,_ = evaluate(paths,settings,"candidate",client=model)
    file = paths.outputs/"human.csv"
    complete_human(file,report)
    reviews = read_human(file,report)
    reviews[0]["score"] = True
    target = paths.outputs/"invalid.json"
    target.write_text(json.dumps(reviews),encoding="utf-8")
    with pytest.raises(LabError):
        read_human(target,report)
    reviews[0].update(score=1,evidence="     x     ")
    target.write_text(json.dumps(reviews),encoding="utf-8")
    with pytest.raises(LabError):
        read_human(target,report)


def test_blank_requests_and_rules_are_invalid():
    with pytest.raises(ValidationError):
        AgentRequest(message="  ")
    with pytest.raises(ValidationError):
        MonitoringRule(metric="escalation_rate",segment={},window_seconds=300,minimum_samples=10,operator="gt",threshold=True,owner="   ",response="          ")


def test_config_blank_does_not_attempt_api(paths,monkeypatch,capsys):
    import src.lab as cli
    monkeypatch.setattr(cli,"Paths",lambda:paths)
    monkeypatch.setattr(cli,"load_settings",lambda p:Settings())
    assert main(["check","--config-only"]) == 2
    assert main(["evaluate"]) == 2
    assert not get_runs(paths)


def test_rubric_revision_preserves_both_judgments(paths,settings,model):
    report,_ = evaluate(paths,settings,"candidate",client=model)
    file = paths.outputs/"human.csv"
    complete_human(file,report)
    rubric_path = paths.root/"rubrics/review.json"
    first,_ = run_judges(paths,settings,report,file,rubric_path,model)
    rubric = json.loads(rubric_path.read_text(encoding="utf-8"))
    rubric["version"] = "review-v2"
    rubric["policy_faithfulness"]["0"] += " Mengubah syarat bersyarat menjadi kewajiban adalah contradiction."
    rubric_path.write_text(json.dumps(rubric),encoding="utf-8")
    second,_ = run_judges(paths,settings,report,file,rubric_path,model)
    assert first["rubric_hash"] != second["rubric_hash"]
    assert len(list((paths.outputs/"judgments").glob("*.json"))) == 2


def test_client_does_not_inherit_another_base_url(settings,monkeypatch):
    from src.agent import build_client
    monkeypatch.setenv("OPENAI_BASE_URL","https://example.invalid/older-project")
    client = build_client(settings)
    try:
        assert str(client.base_url) == "https://api.openai.com/v1/"
    finally:
        client.close()
