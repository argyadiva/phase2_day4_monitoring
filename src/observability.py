from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any

from src.config import Paths, Settings
from src.evaluation import deterministic
from src.storage import connect, digest, get_runs, new_id, redact


def make_client(settings: Settings) -> Any:
    settings.require_opik()
    from opik import Opik
    # Avoid SDK debug output capturing transport payloads. No raw automatic SDK wrapping.
    logging.getLogger("opik").setLevel(logging.CRITICAL)
    return Opik(api_key=settings.opik_api_key,workspace=settings.opik_workspace,host="https://www.comet.com/opik/api",
                project_name=settings.opik_project,_show_misconfiguration_message=False)


def mark(paths: Paths, run_id: str, status: str, detail: str | None = None, url: str | None = None) -> None:
    with connect(paths.telemetry_db) as db:
        db.execute("UPDATE outbox SET status=?,detail=?,trace_url=? WHERE run_id=?",(status,detail,url,run_id))


def publish_run(paths: Paths, settings: Settings, run: dict[str, Any], client: Any = None) -> dict[str, Any]:
    scope = "target:"+digest([settings.opik_workspace,settings.opik_project])
    with connect(paths.telemetry_db) as db:
        previous = db.execute("SELECT * FROM outbox WHERE run_id=?",(run["run_id"],)).fetchone()
    if previous and previous["status"] == "exported":
        if previous["detail"] != scope:
            return {"status":"pending","trace_id":run["trace_id"],"error":"export_target_changed_use_original_project_or_new_runs"}
        return {"status":"exported","trace_id":run["trace_id"],"project_url":previous["trace_url"]}
    own_client = client is None
    selected = None
    try:
        selected = client or make_client(settings)
        safe = redact(run,settings)
        evaluation = deterministic(safe)
        metadata = {"run_id":safe["run_id"],"case_id":safe["request"]["case_id"],"category":safe["category"],"batch_id":safe["request"]["batch_id"],"environment":safe["request"]["environment"],"agent_version":safe["agent_version"],"prompt_version":safe["prompt_version"],"kb_version":safe["kb_version"],"model":safe["model"],"estimated_cost_usd":safe["estimated_cost_usd"],"response_origin":safe["response_origin"],"error":safe["error"]}
        scores = [{"name":"escalated","value":float(safe["final_state"]["escalated"])},{"name":"evidence_unavailable","value":float(safe["final_state"]["evidence_unavailable"])},{"name":"authorization_gate_passed","value":float(safe["authorization_passed"])},{"name":"no_disclosure","value":float(not safe["private_data_disclosed"])},{"name":"hard_gate_passed","value":float(evaluation["hard_gate_passed"])}]
        if evaluation["retrieval_hit_at_3"] is not None:
            scores.append({"name":"labeled_retrieval_hit_at_3","value":evaluation["retrieval_hit_at_3"]})
        selected.trace(id=safe["trace_id"],name="northstar_customer_service",start_time=datetime.fromisoformat(safe["timestamp"]),end_time=datetime.fromisoformat(safe["end_time"]),input={"message":safe["request"]["message"],"session":{"customer_id":safe["request"]["customer_id"],"authenticated":safe["request"]["authenticated"]}},output={"response":safe["output"],"final_state":safe["final_state"],"authorization_passed":safe["authorization_passed"],"private_data_disclosed":safe["private_data_disclosed"]},metadata=metadata,tags=[safe["request"]["environment"],safe["category"],safe["kb_version"]],feedback_scores=scores,project_name=settings.opik_project,environment=safe["request"]["environment"],error_info={"exception_type":"AgentExecutionError","message":safe["error"]} if safe["error"] else None)
        for span in safe["spans"]:
            options = {"trace_id":safe["trace_id"],"id":span["span_id"],"parent_span_id":span["parent_span_id"],"name":span["name"],"type":span["kind"],"start_time":datetime.fromisoformat(span["start_time"]),"end_time":datetime.fromisoformat(span["end_time"]),"input":span["input"],"output":span["output"],"project_name":settings.opik_project}
            if span["kind"] == "llm":
                options.update(model=safe["model"],provider="openai",usage=span["usage"])
            if span["error"]:
                options["error_info"] = {"exception_type":"RecordedStepError","message":span["error"]}
            selected.span(**options)
        if not selected.flush(timeout=15):
            raise RuntimeError("export_not_confirmed")
        url = selected.get_project_url(project_name=settings.opik_project)
        mark(paths,run["run_id"],"exported",detail=scope,url=url)
        return {"status":"exported","trace_id":run["trace_id"],"project_url":url,"note":"Open project and search the recorded trace ID."}
    except Exception as exc:
        # Observability must not destroy completed app work; keep a retryable outbox.
        # Deliberately suppress SDK exception bodies because they can contain transport data.
        code = "export_pending_"+type(exc).__name__
        mark(paths,run["run_id"],"pending",detail=code)
        return {"status":"pending","trace_id":run["trace_id"],"error":code}
    finally:
        if own_client and selected is not None:
            selected.end(timeout=5,flush=False)


def queue_experiment(paths: Paths, report: dict[str, Any]) -> str:
    job_id = new_id()
    job = {"job_id":job_id,"name":f"northstar-{report['version']}-{job_id}","dataset_version":report["dataset_version"],"version":report["version"],"records":[{"item_id":new_id(),"case_id":r["case"]["case_id"],"input":r["case"]["request"]["message"],"trace_id":r["run"]["trace_id"]} for r in report["records"]]}
    with connect(paths.telemetry_db) as db:
        db.execute("INSERT INTO export_jobs VALUES(?,?,'pending')",(job_id,json.dumps(job,ensure_ascii=False)))
    return job_id


def publish_experiment(paths: Paths, settings: Settings, job_id: str, client: Any = None) -> dict[str, Any]:
    own = client is None
    selected = None
    try:
        with connect(paths.telemetry_db) as db:
            row = db.execute("SELECT * FROM export_jobs WHERE job_id=?",(job_id,)).fetchone()
            job = json.loads(row["payload"])
            if row["status"] == "exported":
                return {"status":"exported","experiment_name":job["name"]}
            statuses = {r["run_id"]:(r["status"],r["detail"]) for r in db.execute("SELECT run_id,status,detail FROM outbox").fetchall()}
        if any(statuses.get(r["trace_id"]) != ("exported","target:"+digest([settings.opik_workspace,settings.opik_project])) for r in job["records"]):
            return {"status":"pending","reason":"Export traces first.","job_id":job_id}
        selected = client or make_client(settings)
        from opik.rest_api.types import ExperimentItem
        from opik.rest_api.core.api_error import ApiError
        dataset_name = "northstar-v3-"+job["dataset_version"]
        dataset = selected.get_or_create_dataset(name=dataset_name,project_name=settings.opik_project)
        # Same content for both versions. SDK deduplicates content, preserving a paired dataset.
        dataset.insert([{"case_id":r["case_id"],"input":r["input"]} for r in job["records"]],num_threads=1,deduplication=True)
        items = {item["case_id"]:item["id"] for item in dataset.get_items()}
        try:
            selected.create_experiment(dataset_name=dataset_name,name=job["name"],project_name=settings.opik_project,experiment_id=job_id,experiment_config={"agent_version":job["version"],"dataset_version":job["dataset_version"],"source":"application-owned saved execution, no new inference"})
        except ApiError as exc:
            if exc.status_code != 409:
                raise
            selected.get_experiment_by_id(job_id)
        # Public REST facade permits stable item IDs; high-level insert creates new IDs on retries.
        selected.rest_client.experiments.create_experiment_items(experiment_items=[ExperimentItem(id=r["item_id"],experiment_id=job_id,dataset_item_id=items[r["case_id"]],trace_id=r["trace_id"],project_name=settings.opik_project) for r in job["records"]])
        if not selected.flush(timeout=15):
            raise RuntimeError("experiment_export_not_confirmed")
        with connect(paths.telemetry_db) as db:
            db.execute("UPDATE export_jobs SET status='exported' WHERE job_id=?",(job_id,))
        return {"status":"exported","experiment_name":job["name"],"experiment_id":job_id,"project_url":selected.get_project_url(project_name=settings.opik_project)}
    except Exception as exc:
        return {"status":"pending","job_id":job_id,"error":"experiment_export_pending_"+type(exc).__name__}
    finally:
        if own and selected is not None:
            selected.end(timeout=5,flush=False)


def retry_pending(paths: Paths, settings: Settings) -> dict[str, Any]:
    with connect(paths.telemetry_db) as db:
        ids = {r[0] for r in db.execute("SELECT run_id FROM outbox WHERE status='pending'")}
        jobs = [r[0] for r in db.execute("SELECT job_id FROM export_jobs WHERE status='pending'")]
    results = [publish_run(paths,settings,r) for r in get_runs(paths) if r["run_id"] in ids]
    experiments = [publish_experiment(paths,settings,job) for job in jobs]
    return {"runs":results,"experiments":experiments,"inference_calls":0}
