"""Reference: publish recorded execution timing, with no new agent/model call."""
from datetime import datetime
from typing import Any

from src.telemetry import make_client, trace_tags, verify_trace


def publish(run: dict[str, Any], settings: Any, client: Any = None) -> dict[str, Any]:
    selected = None
    receipt = {"trace_id": run["trace_id"], "workspace": settings.workspace,
               "project": settings.project, "verified": False}
    try:
        selected = client or make_client(settings)
        # TASK 1: one customer request is one root trace. Preserve its stable ID.
        selected.trace(
            id=run["trace_id"], name="northstar_delivery_agent_v4",
            start_time=datetime.fromisoformat(run["started"]),
            end_time=datetime.fromisoformat(run["ended"]),
            input={"question": run["question"]}, output={"response": run["response"]},
            metadata={"run_id": run["run_id"], "prompt_version": run["prompt_version"],
                      "prompt_hash": run["prompt_hash"], "policy_hash": run["policy_hash"],
                      "model": run["model"], "origin": "live-agent", "cost_usd": None,
                      "traffic_phase": run.get("traffic_phase"), "burst_id": run.get("burst_id")},
            tags=trace_tags(run), project_name=settings.project,
            error_info={"exception_type": run["error_type"], "message": "Agent execution failed"}
            if run["error_type"] else None,
        )
        # TASK 2: both operations belong to that trace; neither is a second root.
        for span in run["spans"]:
            options = dict(id=span["id"], trace_id=run["trace_id"], name=span["name"],
                           type=span["type"], input=span["input"], output=span["output"],
                           start_time=datetime.fromisoformat(span["start_time"]),
                           end_time=datetime.fromisoformat(span["end_time"]),
                           project_name=settings.project)
            if span["type"] == "llm":
                options.update(model=run["model"], usage=run["usage"])
                if span.get("error_type"):
                    options["error_info"] = {"exception_type": span["error_type"],
                                             "message": "Model call failed"}
            selected.span(**options)
        # TASK 3: flush uploads; readback proves the server can return this trace.
        flushed = selected.flush(timeout=15)
        receipt["verified"] = bool(flushed and verify_trace(selected, run["trace_id"]))
        receipt["status"] = "VERIFIED" if receipt["verified"] else "UNVERIFIED"
        receipt["project_url"] = selected.get_project_url(project_name=settings.project)
    except Exception as exc:
        receipt.update(status="UNVERIFIED", error_type=type(exc).__name__)
    finally:
        # TASK 4: do not leave background upload threads behind.
        if client is None and selected is not None:
            selected.end(timeout=5, flush=False)
    return receipt
