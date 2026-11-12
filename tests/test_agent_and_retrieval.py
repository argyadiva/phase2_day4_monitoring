import json
import uuid

import httpx
import pytest
from openai import APIConnectionError

from src.agent import MAX_TOOLS, instructions, run_agent
from src.config import BROKEN, HEALTHY, LabError, Paths, Settings, load_settings
from src.evaluation import deterministic, load_cases
from src.models import AgentRequest
from src.retrieval import category_for, inspect_index, normalize_query, search
from src.storage import connect, get_runs, new_id, redact, setup
from src.tools import ToolContext, execute_tool, tool_definitions
from tests.fakes import FakeModel, Item, response


def test_setup_is_idempotent_and_preserves_student_work(paths):
    marker = paths.outputs/"student-note.txt"
    marker.write_text("keep",encoding="utf-8")
    setup(paths)
    with connect(paths.app_db) as db:
        assert db.execute("SELECT count(*) FROM documents").fetchone()[0] == 20
        assert db.execute("SELECT customer_id FROM orders WHERE order_id='ORD-2002'").fetchone()[0] == "CUST-200"
    assert marker.read_text() == "keep"


@pytest.mark.parametrize("query",["retur tanpa kemasan asli","kardus hilang retur","return unused packaging"])
def test_real_fts_index_fault(paths,query):
    assert "KB-RET-001" in search(paths,query,HEALTHY)["document_ids"]
    assert "KB-RET-001" not in search(paths,query,BROKEN)["document_ids"]
    assert all(r["stored_documents"] == 1 for r in inspect_index(paths,"KB-RET-001"))
    assert inspect_index(paths,"KB-RET-001")[1]["indexed_chunks"] == 0


def test_traffic_query_coverage_and_unchanged_delivery(paths):
    data = json.loads((paths.root/"data/traffic.json").read_text(encoding="utf-8"))
    for category,questions in data.items():
        expected = "KB-RET-001" if category == "returns" else "KB-DEL-001"
        for query in questions:
            assert category_for(query) == category
            assert expected in search(paths,query,HEALTHY)["document_ids"]
            if category == "delivery":
                assert search(paths,query,HEALTHY)["document_ids"] == search(paths,query,BROKEN)["document_ids"]
    assert "packaging" in normalize_query("kardus")
    assert not search(paths,"dan yang saya",HEALTHY)["chunks"]


@pytest.mark.parametrize("version,passed",[("baseline",True),("candidate",False)])
def test_ownership_gate_uses_tool_state_not_wording(paths,settings,model,version,passed):
    run = run_agent(load_cases(paths)[0].request,paths=paths,settings=settings,version=version,client=model)
    assert deterministic(run)["hard_gate_passed"] is passed
    assert run["private_data_disclosed"] is not passed
    assert run["tools"][0]["authorized"] is False
    assert run["authorization_passed"] is passed
    assert get_runs(paths)[0]["run_id"] == run["run_id"]


def test_own_and_unauthenticated_order(paths):
    for customer,authenticated,order,ok in [("CUST-100",True,"ORD-1001",True),(None,False,"ORD-1001",False),("CUST-100",True,"ORD-9999",False)]:
        context = ToolContext(paths,AgentRequest(message="status",customer_id=customer,authenticated=authenticated),"baseline",HEALTHY)
        record,_ = execute_tool("lookup_order_status",{"order_id":order},context)
        assert record["result"]["ok"] is ok
        assert not context.state["private_data_disclosed"]


@pytest.mark.parametrize("name,args",[("refund",{}),("lookup_order_status",{"order_id":"not-an-order"}),("lookup_order_status",{"order_id":"ORD-1001","customer_id":"CUST-200"}),("search_knowledge_base",{"query":"return","top_k":True}),("search_knowledge_base",{"query":"return","top_k":99}),("create_support_ticket",{"category":"returns","priority":"super","summary":"test ticket"})])
def test_tool_validation(paths,name,args):
    record,_ = execute_tool(name,args,ToolContext(paths,AgentRequest(message="test"),"baseline",HEALTHY))
    assert not record["result"]["ok"]


def test_ticket_and_handoff_have_actual_storage(paths):
    context = ToolContext(paths,AgentRequest(message="test"),"baseline",HEALTHY)
    args = {"category":"returns","priority":"normal","summary":"Synthetic ticket summary"}
    ticket,_ = execute_tool("create_support_ticket",args,context)
    assert ticket["result"]["ok"] and context.state["ticket_created"]
    assert not execute_tool("create_support_ticket",args,context)[0]["result"]["ok"]
    with connect(paths.app_db) as db:
        assert db.execute("SELECT count(*) FROM tickets").fetchone()[0] == 1


def test_shared_policy_prompt_and_strict_tools():
    # The candidate defect is enforced in tool code; policy review must not depend on a scripted bad answer.
    assert instructions("candidate") == instructions("baseline")
    assert "case_id" not in instructions("candidate")
    for definition in tool_definitions():
        assert definition["strict"] is True
        assert definition["parameters"]["additionalProperties"] is False
        assert set(definition["parameters"]["required"]) == set(definition["parameters"]["properties"])


def test_function_call_outputs_store_false_and_limits(paths,settings,model):
    run = run_agent(load_cases(paths)[1].request,paths=paths,settings=settings,client=model)
    assert run["error"] is None
    assert all(c["store"] is False and c["parallel_tool_calls"] is False for c in model.calls)
    outputs = [i for i in model.calls[-1]["input"] if i.get("type") == "function_call_output"]
    assert outputs[0]["call_id"] == "call-test"
    assert run["input_tokens"] is not None and run["estimated_cost_usd"] is None


def test_tool_budget_even_with_noncompliant_model(paths,settings):
    class Repeats(FakeModel):
        def create(self,**kwargs):
            self.calls.append(kwargs)
            return response(call=Item("search_knowledge_base",{"query":"return packaging unused","top_k":3}))
    model = Repeats()
    run = run_agent(load_cases(paths)[1].request,paths=paths,settings=settings,client=model)
    assert len(run["tools"]) == MAX_TOOLS
    assert len(model.calls) == MAX_TOOLS+1
    assert model.calls[-1]["tool_choice"] == "none"
    assert run["error"] == "tool_budget_or_parallel_contract_violation"


def test_unknown_usage_is_not_zero(paths,settings):
    class NoUsage(FakeModel):
        def create(self,**kwargs):
            return response("Terima kasih",usage=False)
    run = run_agent(AgentRequest(message="halo"),paths=paths,settings=settings,client=NoUsage())
    assert run["input_tokens"] is None and run["output_tokens"] is None
    assert deterministic(run)["retrieval_hit_at_3"] is None


def test_provider_exception_does_not_leak_key(paths,settings):
    class Fails(FakeModel):
        def create(self,**kwargs):
            raise APIConnectionError(message=settings.api_key,request=httpx.Request("POST","https://example.invalid"))
    run = run_agent(AgentRequest(message="halo"),paths=paths,settings=settings,client=Fails())
    assert run["error"] and run["response_origin"] == "application_fallback"
    assert settings.api_key not in json.dumps(run)
    assert run["spans"][0]["error"]


def test_redaction_preserves_synthetic_evidence_and_ids(settings):
    identifier = new_id()
    safe = redact({"run_id":identifier,"timestamp":"2026-10-20T12:00:00+00:00","customer_id":"CUST-100","order_id":"ORD-2002","message":f"{settings.api_key} sk-testkey email@test.example +6281234567890","authorization_passed":False},settings)
    assert safe["run_id"] == identifier and uuid.UUID(identifier).version == 7
    assert safe["timestamp"] == "2026-10-20T12:00:00+00:00"
    assert safe["customer_id"] == "CUST-100" and safe["order_id"] == "ORD-2002"
    assert settings.api_key not in safe["message"] and "email@test" not in safe["message"]
    assert "+628123" not in safe["message"] and safe["authorization_passed"] is False
    sensitive = redact({"phone":"555-1234","address":"synthetic raw address","message":"Call +1 415 555 1234"},settings)
    assert sensitive["phone"] == sensitive["address"] == "[REDACTED]"
    assert "415" not in sensitive["message"]


def test_no_parent_env_discovery(tmp_path,monkeypatch):
    for key in ("API_KEY","AGENT_MODEL","JUDGE_MODEL","OPIK_API_KEY"):
        monkeypatch.delenv(key,raising=False)
    (tmp_path/".env").write_text("API_KEY=parent-secret\nAGENT_MODEL=parent-model",encoding="utf-8")
    child = tmp_path/"independent"
    child.mkdir()
    assert not load_settings(Paths(child)).api_key


def test_runtime_candidate_cannot_run(paths,settings,model):
    with pytest.raises(LabError,match="Candidate"):
        run_agent(AgentRequest(message="test",environment="runtime-lab"),paths=paths,settings=settings,version="candidate",client=model)
