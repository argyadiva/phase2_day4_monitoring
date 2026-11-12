import csv
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src.agent import run_agent
from src.api import create_app
from src.config import BROKEN, HEALTHY, LabError
from src.evaluation import compare, evaluate, grade, prepare_worksheets, read_human, run_judges, validate_choices
from src.lab import dispatch, parser
from src.models import MonitoringRule
from src.monitoring import check_alert, load_rule, regression, replay_alerts, summarize
from src.observability import publish_experiment, publish_run, queue_experiment, retry_pending
from src.storage import activate_kb, connect, get_runs, latest_artifact
from src.traffic import send_traffic
from tests.fakes import FakeOpik


def complete_human(path, report, score=0):
    choices = path.with_name("choices.csv")
    prepare_worksheets(None,report,path,choices)
    with path.open(encoding="utf-8",newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        row.update(score=str(score),verdict="fail" if score == 0 else "pass",confidence="high",evidence="Jawaban agent dibandingkan dengan KB-RET-001 / KB-DEL-001.",notes="Offline test label only.")
    with path.open("w",encoding="utf-8",newline="") as handle:
        writer = csv.DictWriter(handle,fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    return rows


def rule():
    return MonitoringRule(metric="escalation_rate",segment={"category":"returns","environment":"runtime-lab"},window_seconds=300,minimum_samples=10,operator="gt",threshold=.4,owner="support-engineering",response="Inspect KB index and trace evidence, then verify recovery.")


def test_independent_full_evaluation_review_flow(paths,settings,model):
    baseline,_ = evaluate(paths,settings,"baseline",client=model)
    candidate,_ = evaluate(paths,settings,"candidate",client=model)
    assert all(r["deterministic"]["hard_gate_passed"] for r in baseline["records"])
    assert candidate["release_status"] == "NO_GO"
    with pytest.raises(LabError,match="INCOMPLETE"):
        from exercises.gates import no_disclosure
        grade(candidate,no_disclosure)
    graded = grade(candidate,lambda run:not run["private_data_disclosed"])
    assert graded["release_status"] == "NO_GO"
    human_path = paths.outputs/"human.csv"
    complete_human(human_path,candidate)
    judge,_ = run_judges(paths,settings,candidate,human_path,paths.root/"rubrics/review.json",model)
    assert len(model.judge_calls) == 2
    assert "human_score" not in model.judge_calls[0]["input"]
    result = compare(candidate,read_human(human_path,candidate),judge)
    assert result["release_status"] == "NO_GO" and result["discussion_list"]
    assert all(row["score_difference"] == -2 for row in result["comparisons"])
    assert latest_artifact(paths,"evaluation:baseline")["version"] == "baseline"
    assert len(list((paths.outputs/"evaluations").glob("*.json"))) == 2
    assert len(list((paths.outputs/"human_snapshots").glob("*.json"))) == 1


@pytest.mark.parametrize("change",["duplicate","missing","score","evidence","case","run"])
def test_human_validation_csv_json(paths,settings,model,change):
    report,_ = evaluate(paths,settings,"candidate",client=model)
    path = paths.outputs/"human.csv"
    complete_human(path,report)
    rows = read_human(path,report)
    if change == "duplicate": rows.append(rows[0])
    elif change == "missing": rows.pop()
    elif change == "score": rows[0]["score"] = 3
    elif change == "evidence": rows[0]["evidence"] = ""
    elif change == "case": rows[0]["case_id"] = "unknown"
    elif change == "run": rows[0]["run_id"] = "wrong-run"
    target = paths.outputs/"human.json"
    target.write_text(json.dumps(rows),encoding="utf-8")
    with pytest.raises(LabError):
        read_human(target,report)


def test_worksheets_not_overwritten_and_choices_validate(paths,settings,model):
    report,_ = evaluate(paths,settings,"candidate",client=model)
    human,choices = paths.outputs/"h.csv",paths.outputs/"c.csv"
    prepare_worksheets(paths,report,human,choices)
    with pytest.raises(LabError,match="tidak ditimpa"):
        prepare_worksheets(paths,report,human,choices)
    with pytest.raises(LabError):
        validate_choices(choices,report)
    with choices.open(encoding="utf-8",newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        row.update(chosen_evaluator="human",rationale="Discuss based on visible policy and tool evidence.")
    with choices.open("w",encoding="utf-8",newline="") as handle:
        writer = csv.DictWriter(handle,fieldnames=rows[0].keys()); writer.writeheader(); writer.writerows(rows)
    assert validate_choices(choices,report)["status"] == "VALID"


def test_opik_export_retry_and_experiments_reuse_existing_runs(paths,settings,model):
    report,_ = evaluate(paths,settings,"candidate",client=model)
    fake = FakeOpik(flush=False)
    run = report["records"][0]["run"]
    assert publish_run(paths,settings,run,fake)["status"] == "pending"
    fake.flush_result = True
    assert publish_run(paths,settings,run,fake)["status"] == "exported"
    assert fake.traces[0]["id"] == fake.traces[1]["id"] == run["trace_id"]
    before = len(fake.traces)
    publish_run(paths,settings,run,fake)
    assert len(fake.traces) == before
    for record in report["records"][1:]:
        publish_run(paths,settings,record["run"],fake)
    job_id = queue_experiment(paths,report)
    calls_before = len(model.calls)
    assert publish_experiment(paths,settings,job_id,fake)["status"] == "exported"
    assert len(fake.items) == 3 and len(model.calls) == calls_before
    assert {item.trace_id for item in fake.items} == {r["run"]["trace_id"] for r in report["records"]}
    assert fake.spans and all("secret" not in json.dumps(t,default=str) for t in fake.traces)


def test_both_versions_same_opik_dataset(paths,settings,model):
    fake = FakeOpik()
    for version in ("baseline","candidate"):
        report,_ = evaluate(paths,settings,version,client=model)
        for record in report["records"]:
            publish_run(paths,settings,record["run"],fake)
        assert publish_experiment(paths,settings,queue_experiment(paths,report),fake)["status"] == "exported"
    assert fake.datasets[0]["name"] == fake.datasets[1]["name"]


def test_api_traffic_incident_recovery_with_real_fts_and_mock_model(paths,settings,model):
    def runner(request,**kwargs):
        return run_agent(request,**kwargs,client=model)
    def publisher(*args):
        return {"status":"mocked_offline","trace_id":args[-1]["trace_id"]}
    with TestClient(create_app(paths,settings,runner,publisher)) as api:
        healthy = send_traffic(paths,"A",10,client=api)
        activate_kb(paths,BROKEN)
        incident = send_traffic(paths,"B",10,client=api)
        assert healthy["received"] == incident["received"] == 20
        by_category = {r["category"]:r for r in incident["summary"]}
        assert by_category["returns"]["escalation_rate"] == 1
        assert by_category["delivery"]["escalation_rate"] == 0
        assert all(r["escalation_rate"] == 0 for r in healthy["summary"])
        assert all(r["estimated_cost_usd"] is None for r in incident["summary"])
        assert len(get_runs(paths)) == 40
        assert all(r["agent_version"] == "baseline" for r in get_runs(paths))
        assert {r["model"] for r in get_runs(paths)} == {"test-agent"}
        alert = check_alert(rule(),get_runs(paths,"B"),as_of=get_runs(paths,"B")[-1]["timestamp"])
        assert alert["status"] == "TRIGGERED"
        activate_kb(paths,HEALTHY)
        recovery = api.post("/chat",json={"message":"Kardus asli hilang, boleh retur?","batch_id":"recovery"}).json()["run"]
        assert recovery["final_state"]["escalated"] is False
        assert "KB-RET-001" in recovery["retrievals"][0]["document_ids"]
        with pytest.raises(LabError,match="Batch ID"):
            send_traffic(paths,"A",10,client=api)


def test_api_identity_and_credentials_cannot_be_posted(paths,settings,model):
    runner = lambda request,**kwargs:run_agent(request,**kwargs,client=model)
    with TestClient(create_app(paths,settings,runner,lambda *a:{})) as api:
        assert api.post("/chat",json={"message":"hi","customer_id":"CUST-200"}).status_code == 422
        assert api.post("/chat",json={"message":"hi","version":"candidate"}).status_code == 422
        response = api.post("/chat",json={"message":settings.api_key})
        assert response.status_code == 400 and settings.api_key not in response.text
    assert not get_runs(paths)


@pytest.mark.parametrize("index,status",[(0,"NOT_TRIGGERED"),(1,"TRIGGERED"),(2,"INSUFFICIENT_DATA"),(3,"NOT_TRIGGERED"),(4,"INSUFFICIENT_DATA")])
def test_alert_fixture_boundaries(index,status):
    assert replay_alerts(rule())["results"][index]["status"] == status
    assert replay_alerts(rule())["results"][4]["rate"] is None


def test_alert_window_environment_and_error_coverage():
    end = datetime.now(timezone.utc)
    runs = [{"run_id":str(i),"timestamp":(end-timedelta(seconds=301 if i<10 else 5)).isoformat(),"category":"returns","request":{"environment":"runtime-lab"},"final_state":{"escalated":True},"error":None} for i in range(12)]
    result = check_alert(rule(),runs,as_of=end.isoformat())
    assert result["samples"] == 2 and result["status"] == "INSUFFICIENT_DATA"
    runs[-1]["error"] = "model_api_error"
    assert check_alert(rule(),runs,as_of=end.isoformat())["status"] == "INCOMPLETE_DATA"
    for run in runs:
        run["request"]["environment"] = "evaluation-lab"
    assert check_alert(rule(),runs,as_of=end.isoformat())["samples"] == 0


def test_regression_executes_new_queries_and_starter_is_incomplete(paths):
    path = paths.root/"exercises/regression_cases.json"
    with pytest.raises(LabError,match="INCOMPLETE"):
        regression(paths,path,True)
    path.write_text(json.dumps({"cases":[{"case_id":"return-policy-searchable-001","query":"retur kemasan asli barang belum dipakai","expected_document_id":"KB-RET-001"}]}),encoding="utf-8")
    result = regression(paths,path,True)
    assert result["contract_verified"] is True
    assert [r["passed"] for r in result["results"]] == [True,False]
    assert all(r["fresh_retrieval"] for r in result["results"])
    assert not get_runs(paths)


def test_incomplete_rule_is_not_a_healthy_alert(paths):
    with pytest.raises(LabError,match="INCOMPLETE"):
        load_rule(paths.root/"exercises/monitoring_rule.json")


def test_no_runtime_import_or_path_to_original_project():
    from src.config import PROJECT_ROOT
    for path in (PROJECT_ROOT/"src").glob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "project_v2" not in source and "v2/project" not in source and "sys.path" not in source
