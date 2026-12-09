"""Bounded HTTP traffic and read-only Opik verification, not direct agent calls."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from numbers import Real
from pathlib import Path
import time
from typing import Callable

import httpx

from src.common import ROOT, LabError, now, read, save, settings, uid
from src.telemetry import make_client

METRIC = "northstar_clarity_ui"


def simulate(base_url: str, phase: str, requests: int = 10, concurrency: int = 2,
             client=None) -> dict:
    if phase not in {"monitoring", "judge"} or not 1 <= requests <= 50 or not 1 <= concurrency <= 5:
        raise LabError("Use phase monitoring|judge, 1–50 requests and 1–5 concurrency")
    selected = client or httpx.Client(timeout=httpx.Timeout(120, connect=5), trust_env=False)
    started, burst_id = now(), uid()
    try:
        selected.get(base_url.rstrip("/") + "/health").raise_for_status()
        questions = read(ROOT / "data/questions.json")

        def send(index: int) -> dict:
            item = questions[index % len(questions)]
            row = {"index": index + 1, "case_id": item["id"], "question": item["question"]}
            clock = time.perf_counter()
            try:
                response = selected.post(base_url.rstrip("/") + "/agent", json={
                    "question": item["question"], "phase": phase, "burst_id": burst_id})
                row["http_status"] = response.status_code
                payload = response.json()
                if not isinstance(payload, dict):
                    raise ValueError("Expected object")
                for key in ["run", "receipt", "run_id", "trace_id", "response", "status",
                            "agent_latency_ms", "error_type", "telemetry", "project", "workspace"]:
                    if key in payload:
                        row[key] = payload[key]
                row["outcome"] = "completed" if response.status_code == 200 and payload.get("status") == "completed" else "failed"
            except httpx.TimeoutException:
                # Server may still finish: never retry a billable request automatically.
                row.update(outcome="unknown", error_type="TimeoutException")
            except (httpx.HTTPError, ValueError) as exc:
                row.update(outcome="failed", error_type=type(exc).__name__)
            row["http_latency_ms"] = round((time.perf_counter() - clock) * 1000, 2)
            return row

        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            rows = list(pool.map(send, range(requests)))
        return {"burst_id": burst_id, "phase": phase, "started": started, "ended": now(),
                "base_url": base_url, "concurrency": concurrency, "items": rows,
                "summary": {"attempted": requests,
                            **{key: sum(r["outcome"] == key for r in rows) for key in ["completed", "failed", "unknown"]},
                            "telemetry_verified": sum(r.get("telemetry", {}).get("verified") is True for r in rows)}}
    finally:
        if client is None:
            selected.close()


def score_result(scores: list, metric: str = METRIC) -> dict:
    matching = [s for s in scores if getattr(s, "name", None) == metric]
    if not matching:
        return {"status": "missing", "score": None, "reason": None}
    score = matching[-1]
    value, reason = getattr(score, "value", None), getattr(score, "reason", None)
    valid = (isinstance(value, Real) and not isinstance(value, bool) and value in (0, 1, 2)
             and isinstance(reason, str) and bool(reason.strip()))
    return {"status": "scored" if valid else "invalid", "score": value, "reason": reason}


def verify(manifest: dict, config, wait_seconds: int = 180, client=None,
           sleep: Callable = time.sleep, clock: Callable = time.monotonic,
           metric: str = METRIC) -> dict:
    if not 0 <= wait_seconds <= 180:
        raise LabError("wait-seconds must be between 0 and 180")
    if manifest.get("phase") not in {"monitoring", "judge"} or not manifest.get("items"):
        raise LabError("Use a nonempty monitoring or judge traffic manifest")
    for item in manifest["items"]:
        if item.get("project") and (item["project"], item.get("workspace")) != (config.project, config.workspace):
            raise LabError("Use the same workspace/project as the traffic manifest")
    selected = client or make_client(config)
    deadline = clock() + wait_seconds
    try:
        while True:
            rows = []
            for item in manifest["items"]:
                row = {"index": item["index"], "trace_id": item.get("trace_id"),
                       "trace_readable": False, "status": "unverified", "score": None, "reason": None}
                if item.get("trace_id"):
                    try:
                        trace = selected.get_trace_content(item["trace_id"])
                        if trace.id == item["trace_id"]:
                            row["trace_readable"] = True
                            row.update(score_result(getattr(trace, "feedback_scores", None) or [], metric))
                    except Exception as exc:
                        row["error_type"] = type(exc).__name__
                if item.get("outcome") != "completed":
                    row["status"] = "unknown" if item.get("outcome") == "unknown" else "agent_failed"
                rows.append(row)
            pending = any(r["status"] in {"missing", "unverified"} for r in rows)
            if manifest["phase"] != "judge":
                pending = any(not r["trace_readable"] and r["status"] != "agent_failed" for r in rows)
            if not pending or clock() >= deadline:
                break
            sleep(min(5, max(0, deadline - clock())))
        return {"burst_id": manifest["burst_id"], "phase": manifest["phase"], "metric": metric,
                "items": rows, "summary": {"attempted": len(rows),
                    "traces_readable": sum(r["trace_readable"] for r in rows),
                    **{key: sum(r["status"] == key for r in rows)
                       for key in ["scored", "missing", "invalid", "unverified", "agent_failed", "unknown"]}}}
    finally:
        if client is None:
            selected.end(timeout=5, flush=False)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    run = subs.add_parser("run")
    run.add_argument("--phase", choices=["monitoring", "judge"], required=True)
    run.add_argument("--requests", type=int, default=10)
    run.add_argument("--concurrency", type=int, default=2)
    run.add_argument("--base-url", default="http://127.0.0.1:8000")
    check = subs.add_parser("verify")
    check.add_argument("--manifest", type=Path, required=True)
    check.add_argument("--wait-seconds", type=int, default=180)
    check.add_argument("--metric", default=METRIC, help="Exact feedback score name configured in Opik")
    args = parser.parse_args()
    try:
        if args.command == "run":
            report = simulate(args.base_url, args.phase, args.requests, args.concurrency)
            path = save("traffic", report)
            result = {"manifest": str(path), "burst_id": report["burst_id"],
                      "phase": report["phase"], "summary": report["summary"]}
            ok = report["summary"]["completed"] == args.requests
        else:
            report = verify(read(args.manifest), settings(), args.wait_seconds, metric=args.metric)
            path = save("traffic-verification", report)
            result = {"verification": str(path), **report}
            summary = report["summary"]
            ok = (summary["scored"] == summary["attempted"] if report["phase"] == "judge"
                  else summary["traces_readable"] == summary["attempted"])
        print(json.dumps(result, ensure_ascii=True, indent=2))
        return 0 if ok else 1
    except (LabError, OSError, ValueError, KeyError, httpx.HTTPError) as exc:
        print(json.dumps({"status": "INPUT_OR_SERVICE_ERROR", "error_type": type(exc).__name__,
                          "hint": "Check server, manifest, configuration and bounded limits; no requests were retried."}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
