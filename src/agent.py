"""One controlled policy-lookup tool, then one model call; no autonomous loop."""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from src.common import ROOT, LabError, Settings, model_client, now, read, uid, usage


def lookup_delivery_policy() -> dict[str, str]:
    return {"document_id": "KB-DEL-001",
            "text": (ROOT / "data/delivery-policy.md").read_text(encoding="utf-8")}


def run_agent(question: str, version: str, config: Settings, client: Any = None) -> dict[str, Any]:
    if not question.strip():
        raise LabError("Question must not be empty")
    prompts = read(ROOT / "data/prompts.json")
    if version not in prompts:
        raise LabError("Unknown prompt version")
    config.require_model()
    started, clock = now(), time.perf_counter()
    tool_start = now()
    policy = lookup_delivery_policy()
    tool_end = now()
    prompt = prompts[version]
    record: dict[str, Any] = {
        "run_id": uid(), "trace_id": uid(), "question": question,
        "response": None, "status": "error", "error_type": None,
        "started": started, "model": config.agent_model, "prompt_version": version,
        "prompt_hash": hashlib.sha256(prompt.encode()).hexdigest(),
        "policy": policy, "policy_hash": hashlib.sha256(policy["text"].encode()).hexdigest(),
        "usage": {"input_tokens": None, "output_tokens": None}, "cost_usd": None,
        "spans": [{"id": uid(), "name": "lookup_delivery_policy", "type": "tool",
                   "start_time": tool_start, "end_time": tool_end,
                   "input": {"document_id": policy["document_id"]}, "output": policy}],
    }
    llm_start = now()
    selected = None
    try:
        selected = client or model_client(config)
        response = selected.responses.create(
            model=config.agent_model, instructions=prompt,
            input=json.dumps({"question": question, "policy": policy}),
            max_output_tokens=600, store=False,
        )
        if not response.output_text or getattr(response, "status", "completed") != "completed":
            raise LabError("Agent returned no complete response")
        record.update(response=response.output_text, status="completed", usage=usage(response))
    except Exception as exc:
        # Preserve completed work and classify failure without logging SDK payloads.
        record["error_type"] = type(exc).__name__
    finally:
        record["spans"].append({"id": uid(), "name": "generate_answer", "type": "llm",
                                "start_time": llm_start, "end_time": now(),
                                "input": {"question": question, "policy": policy, "instructions": prompt},
                                "output": {"response": record["response"]},
                                "error_type": record["error_type"]})
        record.update(ended=now(), latency_ms=round((time.perf_counter() - clock) * 1000, 2))
        if client is None and selected is not None:
            selected.close()
    return record
