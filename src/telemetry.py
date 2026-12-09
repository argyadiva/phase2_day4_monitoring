"""Shared connection/readback helpers; instrumentation is the participant exercise."""
from __future__ import annotations

import logging
import time
from typing import Any

from src.common import LabError, Settings


def trace_tags(run: dict) -> list[str]:
    tags = ["module14-v4", run["prompt_version"]]
    if run.get("traffic_phase"):
        tags.append("phase:" + run["traffic_phase"])
    if run.get("burst_id"):
        tags.append("burst:" + run["burst_id"])
    if (run.get("traffic_phase") == "judge" and run["status"] == "completed"
            and isinstance(run.get("response"), str) and run["response"].strip()):
        tags.append("judge-ready")
    return tags


def make_client(config: Settings) -> Any:
    config.require_opik()
    from opik import Opik
    logging.getLogger("opik").setLevel(logging.CRITICAL)
    return Opik(api_key=config.opik_api_key, workspace=config.workspace,
                project_name=config.project, host="https://www.comet.com/opik/api",
                _show_misconfiguration_message=False)


def verify_trace(client: Any, trace_id: str, expected_score: dict | None = None) -> bool:
    # Bounded polling accommodates asynchronous ingestion; never rerun inference.
    for attempt in range(6):
        try:
            trace = client.get_trace_content(trace_id)
            if trace.id == trace_id:
                if expected_score is None:
                    return True
                scores = getattr(trace, "feedback_scores", None) or []
                if any(s.name == "response_clarity" and s.value == expected_score["score"]
                       and s.reason == expected_score["reason"] for s in scores):
                    return True
        except Exception:
            pass  # A bounded readback failure is reported as unverified, never success.
        if attempt < 5:
            time.sleep(1)
    return False


def attach_score(run: dict, judgment: dict, receipt: dict, config: Settings,
                 client: Any = None) -> dict:
    if (judgment["status"] != "scored" or judgment["run_id"] != run["run_id"]
            or judgment["trace_id"] != run["trace_id"]):
        raise LabError("Only a scored judgment of this saved run can be attached")
    if not receipt.get("verified") or receipt.get("trace_id") != run["trace_id"]:
        raise LabError("Publish and verify this agent trace before attaching its score")
    if (receipt.get("workspace"), receipt.get("project")) != (config.workspace, config.project):
        raise LabError("Configured Opik destination differs from the trace receipt")
    selected = None
    try:
        selected = client or make_client(config)
        result = judgment["result"]
        selected.log_traces_feedback_scores(
            [{"id": run["trace_id"], "name": "response_clarity",
              "value": result["score"], "reason": result["reason"]}],
            project_name=config.project,
        )
        flushed = selected.flush(timeout=15)
        verified = bool(flushed and verify_trace(selected, run["trace_id"], result))
        return {"status": "VERIFIED" if verified else "UNVERIFIED", "verified": verified,
                "trace_id": run["trace_id"], "project": config.project,
                "workspace": config.workspace}
    except Exception as exc:
        return {"status": "UNVERIFIED", "verified": False, "error_type": type(exc).__name__}
    finally:
        if client is None and selected is not None:
            selected.end(timeout=5, flush=False)
