# Northstar — Native Opik Evaluation Worksheet

Copy to `outputs/ui-evaluation.md`. Use your own IDs and observations. Keep original human-review JSON files saved before evaluation; do not include their labels in the judge prompt.

## Configuration and single-case checkpoint

- Workspace/project:
- Native evaluator name: `northstar_clarity_ui`
- Native judge model:
- Saved evaluator prompt filename/version:
- Scope/filter/sampling/cost cap:
- Agent run ID / trace ID:
- Human-review file saved before judge:
- Human score and reason:
- Native score and reason (or missing/failed):
- Exact response excerpt supporting your interpretation:
- Human/judge agreement or disagreement, with explanation:
- Human review needed? Why?
- Screenshot filenames: trace tree / configuration / native result / Disabled status:
- Automatic scoring status after manual run: Disabled / other (explain)

## Matched baseline/improved comparison

Use the same five questions, model, policy, and native evaluator. Record all rows, including failures. A native score of 0 is a valid judgment; a missing score is not zero. Do not infer judge latency/cost from agent duration.

| Case | Baseline trace ID | Improved trace ID | Human scores before → after | Native scores before → after | Agent latency ms before → after | Native result status / reason summary |
| --- | --- | --- | --- | --- | --- | --- |
| delivery-start | | | | | | |
| weekends | | | | | | |
| order-clock | | | | | | |
| express | | | | | | |
| guarantee | | | | | | |

- Baseline batch path / prompt hash:
- Improved batch path / prompt hash:
- Exact agent instruction change:
- Baseline attempted / completed / scored / missing-or-failed:
- Improved attempted / completed / scored / missing-or-failed:
- Native judge latency / usage / cost: measured values with source, or unknown:
- One paired explanation with actual response excerpts and both judge reasons:
- Limits of this five-question comparison:

## Independent sixth question

- Question and predicted clarity criteria:
- Run / trace ID:
- Independent human score/reason and saved file:
- Native score/reason or explicit failure:
- Is clarity sufficient? What else would you check?
- Confirm automatic scoring remains Disabled:
