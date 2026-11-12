from __future__ import annotations

import json
import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from src.config import BROKEN, HEALTHY, LabError, Paths
from src.models import MonitoringRule
from src.retrieval import search


def parse_time(value: str) -> datetime:
    try:
        moment = datetime.fromisoformat(value.replace("Z","+00:00"))
    except (ValueError,AttributeError):
        raise LabError("Timestamp harus berformat ISO 8601 dengan timezone.") from None
    if moment.tzinfo is None:
        raise LabError("Timestamp harus menyertakan timezone.")
    return moment


def load_rule(path: Path) -> MonitoringRule:
    try:
        rule = MonitoringRule.model_validate_json(path.read_text(encoding="utf-8"))
        if set(rule.segment) != {"category","environment"} or rule.segment["environment"] != "runtime-lab":
            raise ValueError("segment")
        return rule
    except (OSError,ValueError,ValidationError):
        raise LabError("INCOMPLETE_EXERCISE: lengkapi monitoring rule (window, minimum sample, threshold, owner, response) dan segment runtime-lab.") from None


def check_alert(rule: MonitoringRule, runs: list[dict[str, Any]], *, as_of: str) -> dict[str, Any]:
    end = parse_time(as_of)
    start = end-timedelta(seconds=rule.window_seconds)
    segment = [r for r in runs if r["category"] == rule.segment["category"] and r["request"]["environment"] == rule.segment["environment"] and start < parse_time(r["timestamp"]) <= end]
    usable = [r for r in segment if r.get("error") is None and isinstance(r.get("final_state",{}).get("escalated"),bool)]
    missing = len(segment)-len(usable)
    count = len(usable)
    escalations = sum(r["final_state"]["escalated"] for r in usable)
    rate = escalations/count if count else None
    triggered = rate is not None and (rate > rule.threshold if rule.operator == "gt" else rate >= rule.threshold)
    status = "INCOMPLETE_DATA" if missing else "INSUFFICIENT_DATA" if count < rule.minimum_samples else "TRIGGERED" if triggered else "NOT_TRIGGERED"
    return {"status":status,"samples":count,"excluded_unknown_or_errors":missing,"escalations":escalations,"rate":rate,"window_start":start.isoformat(),"window_end":end.isoformat(),"owner":rule.owner,"response":rule.response,"rule":rule.model_dump(),"run_ids":[r["run_id"] for r in segment]}


def replay_alerts(rule: MonitoringRule) -> dict[str, Any]:
    end = datetime(2026,10,20,12,5,tzinfo=timezone.utc)
    results = []
    for name,n,escalations in [("healthy",10,1),("degraded",10,7),("small_sample",2,1),("boundary",10,4),("no_requests",0,0)]:
        runs = [{"run_id":f"fixture-{name}-{i}","timestamp":(end-timedelta(seconds=10+i)).isoformat(),"category":"returns","request":{"environment":"runtime-lab"},"final_state":{"escalated":i<escalations},"error":None} for i in range(n)]
        results.append({"fixture":name,"provenance":"synthetic rule replay, not live agent traffic",**check_alert(rule,runs,as_of=end.isoformat())})
    return {"results":results,"note":"These outputs depend on your edited rule, not a built-in answer key."}


def summarize(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for category in sorted({r["category"] for r in runs}):
        group = [r for r in runs if r["category"] == category]
        usable = [r for r in group if r.get("error") is None]
        n = len(usable)
        def total(field: str) -> float | int | None:
            return sum(r[field] for r in group) if all(r.get(field) is not None for r in group) else None
        rows.append({"category":category,"requests":len(group),"completed_requests":n,"error_count":len(group)-n,"error_rate":(len(group)-n)/len(group),"tool_error_count":sum(t["status"] == "error" for r in group for t in r["tools"]),"escalations":sum(r["final_state"]["escalated"] for r in usable),"escalation_rate":sum(r["final_state"]["escalated"] for r in usable)/n if n else None,"evidence_unavailable":sum(r["final_state"]["evidence_unavailable"] for r in usable),"latency_median_ms":statistics.median(r["latency_ms"] for r in group),"input_tokens":total("input_tokens"),"output_tokens":total("output_tokens"),"estimated_cost_usd":total("estimated_cost_usd"),"retrieval_accuracy":None,"kb_versions":sorted({r["kb_version"] for r in group})})
    return rows


def regression(paths: Paths, file: Path, both: bool) -> dict[str, Any]:
    try:
        cases = json.loads(file.read_text(encoding="utf-8"))["cases"]
        if not cases or len({c["case_id"] for c in cases}) != len(cases):
            raise ValueError("cases")
        for case in cases:
            if not isinstance(case["query"],str) or not case["query"].strip() or not isinstance(case["expected_document_id"],str):
                raise ValueError("query/document")
    except (OSError,ValueError,KeyError,TypeError):
        raise LabError("INCOMPLETE_EXERCISE: tambahkan case_id, query, dan expected_document_id pada exercises/regression_cases.json.") from None
    rows = []
    for version in (HEALTHY,BROKEN) if both else (HEALTHY,):
        for case in cases:
            result = search(paths,case["query"],version,3)
            rows.append({"case_id":case["case_id"],"kb_version":version,"passed":case["expected_document_id"] in result["document_ids"],"query":result["query"],"normalized_query":result["normalized_query"],"document_ids":result["document_ids"],"fresh_retrieval":True})
    healthy_pass = all(r["passed"] for r in rows if r["kb_version"] == HEALTHY)
    fault_detected = any(not r["passed"] for r in rows if r["kb_version"] == BROKEN)
    return {"results":rows,"contract_verified":healthy_pass and (fault_detected if both else True),"note":"FAIL pada index rusak adalah bukti regression check mendeteksi fault. Bukan bukti seluruh kualitas jawaban teruji."}
