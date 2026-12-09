from copy import deepcopy
from types import SimpleNamespace as NS
from threading import Lock
import json
import time

from fastapi.testclient import TestClient
import httpx
import pytest

from src.agent import run_agent
from src.api import DEFAULT_QUESTION, create_app
from src.common import LabError, Settings, uid
from src.telemetry import trace_tags
from src.traffic import METRIC, score_result, simulate, verify
from solution.instrumentation import publish
from test_workflow import CONFIG, Model, Opik


def test_custom_feedback_metric():
    scores = [NS(name="test1", value=2, reason="Both requested details are explicit.")]
    assert score_result(scores)["status"] == "missing"
    assert score_result(scores, metric="test1")["status"] == "scored"
    client = NS(get_trace_content=lambda trace_id: NS(id=trace_id, feedback_scores=scores))
    report = verify({"phase": "judge", "burst_id": "example", "items": [
        {"index": 1, "trace_id": "example", "outcome": "completed"}]}, CONFIG,
        wait_seconds=0, client=client, metric="test1")
    assert report["metric"] == "test1" and report["summary"]["scored"] == 1


@pytest.fixture
def api_factory(tmp_path, monkeypatch):
    monkeypatch.setattr("src.common.ROOT", tmp_path)
    def build(publisher=None, fail=False):
        return TestClient(create_app(publisher=publisher, config_factory=lambda: CONFIG,
            runner=lambda q, v, c: run_agent(q, v, c, client=Model(fail=fail))))
    return build


def test_health_swagger_and_uninstrumented_agent(api_factory, monkeypatch):
    # Exercise the initial classroom state even after participants edit the starter.
    monkeypatch.setattr("starter.instrumentation.publish", lambda run, config: {
        "status": "NOT_INSTRUMENTED", "verified": False, "trace_id": run["trace_id"]})
    client = api_factory()
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/docs").status_code == 200
    schema = client.get("/openapi.json").json()
    example = schema["paths"]["/agent"]["post"]["requestBody"]["content"]["application/json"]["examples"]["delivery"]["value"]
    assert example["question"] == DEFAULT_QUESTION and "security" not in schema
    response = client.post("/agent", json=example)
    assert response.status_code == 200
    body = response.json()
    assert body["telemetry"]["status"] == "NOT_INSTRUMENTED"
    assert json.loads(__import__('pathlib').Path(body["run"]).read_text(encoding="utf-8"))["response"] == body["response"]


@pytest.mark.parametrize("payload", [{}, {"question": ""}, {"question": "  "},
    {"question": "x"*2001}, {"question": 123}, {"question": "ok", "phase": "other"},
    {"question": "ok", "burst_id": "bad"}, {"question": "ok", "unexpected": 1}])
def test_invalid_inquiries(api_factory, payload):
    assert api_factory().post("/agent", json=payload).status_code == 422


def test_instrumented_api_and_judge_gate(api_factory):
    opik = Opik()
    client = api_factory(lambda r,c: publish(r,c,opik))
    burst = uid()
    body = client.post("/agent", json={"question": "When?", "phase": "judge", "burst_id": burst}).json()
    assert body["telemetry"]["verified"]
    assert len(opik.traces)==1 and len(opik.spans)==2
    assert {"module14-v4","judge-ready","phase:judge","burst:"+burst} <= set(opik.traces[0]["tags"])
    assert all(s["trace_id"] == body["trace_id"] for s in opik.spans)
    assert opik.traces[0]["metadata"]["burst_id"] == burst


def test_api_preserves_answer_on_publisher_exception(api_factory):
    def down(*args):
        raise ConnectionError("secret transport payload")
    response=api_factory(down).post("/agent", json={"question":"When?"})
    assert response.status_code==200 and response.json()["response"]
    assert response.json()["telemetry"]["status"]=="UNVERIFIED"
    assert "secret" not in response.text


def test_failed_agent_saved_and_not_judge_eligible(api_factory):
    opik=Opik()
    response=api_factory(lambda r,c:publish(r,c,opik),fail=True).post("/agent",json={"question":"When?","phase":"judge"})
    assert response.status_code==502 and response.json()["run"]
    assert "judge-ready" not in opik.traces[0]["tags"]
    assert "secret" not in response.text


def test_missing_model_configuration_is_safe():
    client=TestClient(create_app(config_factory=Settings))
    assert client.post("/agent",json={"question":"When?"}).status_code==503


@pytest.mark.parametrize("phase,status,response,eligible",[
    ("judge","completed","answer",True),("judge","error",None,False),
    ("judge","completed"," ",False),("monitoring","completed","answer",False),
    ("swagger","completed","answer",False)])
def test_trace_tag_eligibility(phase,status,response,eligible):
    run={"prompt_version":"baseline","traffic_phase":phase,"status":status,"response":response}
    assert ("judge-ready" in trace_tags(run)) is eligible


def test_simulator_real_http_contract_counts_and_concurrency():
    lock=Lock();state={"active":0,"max":0,"calls":[]}
    def handle(req):
        if req.url.path=="/health":return httpx.Response(200,json={"status":"ok"})
        with lock:
            state["active"]+=1;state["max"]=max(state["max"],state["active"])
            state["calls"].append(json.loads(req.content))
        time.sleep(.01)
        with lock:state["active"]-=1
        return httpx.Response(200,json={"status":"completed","trace_id":uid(),"telemetry":{"verified":True}})
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        report=simulate("http://test","monitoring",10,2,client)
    assert report["summary"]=={"attempted":10,"completed":10,"failed":0,"unknown":0,"telemetry_verified":10}
    assert state["max"]==2 and len(state["calls"])==10
    assert {x["burst_id"] for x in state["calls"]}=={report["burst_id"]}
    assert len({x["question"] for x in state["calls"]})==5


def test_simulator_timeout_no_retry_and_partial_failure():
    calls=[]
    def handle(req):
        if req.url.path=="/health":return httpx.Response(200,json={})
        calls.append(req)
        if len(calls)==1:raise httpx.ReadTimeout("secret")
        return httpx.Response(502,json={"status":"error","run":"saved.json"})
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        report=simulate("http://test","judge",2,1,client)
    assert len(calls)==2 and report["summary"]["unknown"]==1 and report["summary"]["failed"]==1
    assert "secret" not in str(report)


@pytest.mark.parametrize("n,c",[(0,2),(51,2),(10,0),(10,6)])
def test_simulator_rejects_unbounded_work(n,c):
    with pytest.raises(LabError):simulate("http://test","judge",n,c)


@pytest.mark.parametrize("value,reason,status",[(0,"unclear","scored"),(2,"clear","scored"),
    (3,"bad","invalid"),(True,"bad","invalid"),(1,"","invalid"),("2","bad","invalid")])
def test_native_score_validation(value,reason,status):
    assert score_result([NS(name=METRIC,value=value,reason=reason)])["status"]==status
    assert score_result([])["status"]=="missing"


def test_verification_linkage_missing_invalid_and_no_extra_calls():
    class Reader:
        def __init__(self):self.calls=[]
        def get_trace_content(self,id):
            self.calls.append(id)
            scores=[] if id=="b" else [NS(name=METRIC,value=0 if id=="a" else 9,reason="reason")]
            return NS(id=id,feedback_scores=scores)
    manifest={"burst_id":"burst","phase":"judge","items":[
        {"index":i,"trace_id":id,"outcome":"completed","project":CONFIG.project,"workspace":CONFIG.workspace}
        for i,id in enumerate("abc",1)]}
    before=deepcopy(manifest);reader=Reader()
    result=verify(manifest,CONFIG,0,reader)
    assert result["summary"]["scored"]==1 and result["items"][0]["score"]==0
    assert result["summary"]["missing"]==1 and result["summary"]["invalid"]==1
    assert manifest==before and reader.calls==list("abc")
    with pytest.raises(LabError):verify(manifest,Settings(project="wrong"),0,reader)


def test_verification_bounded_wait_outage():
    class Down:
        def get_trace_content(self,id):raise ConnectionError("secret")
    tick=[0];sleeps=[]
    def sleep(n):sleeps.append(n);tick[0]+=n
    manifest={"burst_id":"b","phase":"judge","items":[{"index":1,"trace_id":"t","outcome":"completed"}]}
    result=verify(manifest,CONFIG,10,Down(),sleep,lambda:tick[0])
    assert sum(sleeps)==10 and result["summary"]["unverified"]==1 and "secret" not in str(result)


def test_empty_manifest_never_passes():
    with pytest.raises(LabError):verify({"phase":"judge","items":[]},CONFIG,0,Opik())


def test_incomplete_starter_return_preserves_api_answer(api_factory):
    result=api_factory(lambda *a:None).post("/agent",json={"question":"When?"})
    assert result.status_code==200 and result.json()["response"]
    assert result.json()["telemetry"]["status"]=="UNVERIFIED"
