# Saved Examples for an Outage

These examples are **teaching fixtures**, not evidence of a successful live connection or a model benchmark. Real development-run verification is recorded separately in `verification.md`.

## Example A — Opik unavailable, response retained

```json
{
  "run_id": "example-only",
  "status": "completed",
  "response": "Standard delivery normally takes 3–5 business days from carrier acceptance.",
  "telemetry": {"status": "UNVERIFIED", "verified": false, "error_type": "ConnectionError"}
}
```

Which work succeeded? The agent produced and saved its response. Which work is unproven? Cloud ingestion. Recover by publishing the saved execution after resolving connectivity; no new model call is needed.

## Example B — Judge model access denied

```json
{
  "status": "unscored",
  "result": null,
  "error_type": "PermissionError",
  "usage": {"input_tokens": null, "output_tokens": null}
}
```

Do not attach a made-up zero or a passing score. Correct model access, retain the original agent response and previous failure artifact, then judge the same saved answer. Real SDK exception class names vary by failure.

## Example C — Human/AI comparison without a live model

Read `project/data/practice.json`. Assign scores and write explanations before opening the instructor answer key. Discuss which requested details each answer communicates. This can teach rubric application during an outage; it is not a real AI judge call or independent calibration study.

## Example D — Missing score readback

```json
{"status": "UNVERIFIED", "verified": false}
```

A valid local judgment can exist while the score is missing in Opik. Reuse the saved judgment and matching trace receipt to retry `attach`; do not rerun the agent or judge solely to repair telemetry.
