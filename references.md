# References and Compatibility — Module 14 v4

Checked 9 December 2026. SDK behavior was also inspected in the installed pinned versions. Recheck access, UI labels, and provider compatibility before teaching.

| Source | Use in the module |
| --- | --- |
| [Opik quickstart](https://www.comet.com/docs/opik/quickstart) | Configuration and first trace; automatic instrumentation as a later alternative |
| [Opik Python client reference](https://www.comet.com/docs/opik/python-sdk-reference/Opik.html) | Manual `trace`, `span`, `flush`, `get_trace_content`, feedback-score calls, project URL |
| [Trace/span reference](https://www.comet.com/docs/opik/python-sdk-reference/Objects/Trace.html) | Execution timing, nesting, model metadata, usage |
| [UUIDv7 ingestion validation](https://www.comet.com/docs/opik/self-host/configure/uuid_validation) | Caller-chosen trace/span IDs must be UUIDv7; supplied helper uses `uuid6.uuid7()` |
| [Log feedback scores](https://www.comet.com/docs/opik/tracing/advanced/annotate_traces) | Attach `response_clarity` and reason to an existing agent trace |
| [Custom judge guide](https://www.comet.com/docs/opik/evaluation/custom_llm_judge_metrics) | Narrow criterion and independent review comparison; v4 keeps prompt visible in Python |
| [OpenAI structured outputs](https://platform.openai.com/docs/guides/structured-outputs) | Pydantic structured parsing contract used by judge adapter |
| [OpenAI Python SDK](https://github.com/openai/openai-python) | Responses API, typed parsing, timeouts, retry configuration |

## Pinned runtime

`project/requirements.txt` pins OpenAI 2.54.0, Opik 2.2.138, Pydantic 2.14.2, python-dotenv 1.2.4, pytest 9.2.0, and uuid6 2025.0.1. These exact versions are installed in the repository's existing v3 virtual environment used for development checks. v4 instructions create a separate environment. See verification for the measured checks, model availability, and ingestion status.

A custom endpoint must support Responses generation and structured parsing; an OpenAI-compatible label alone is insufficient. No fixed model name or unverified pricing is required by the participant code. Opik account limits and native online evaluator/alert availability are not assumed by the core lab. Explicit inputs/outputs are synthetic and selected manually rather than automatically tracing every provider payload.

## FastAPI traffic classroom sources — checked 10 December 2026

- [FastAPI OpenAPI request examples](https://fastapi.tiangolo.com/tutorial/schema-extra-example/): ready-to-run Swagger inquiry.
- [FastAPI synchronous route handling](https://fastapi.tiangolo.com/async/): the supplied blocking model/SDK work runs in a synchronous endpoint.
- [Opik online evaluation rules](https://www.comet.com/docs/opik/production/online-evaluation/rules/): scope, tag filters, sampling, enabled/paused states, and evaluation on newly logged matching traces.
- [Opik project dashboards](https://www.comet.com/docs/opik/tracing/dashboards/dashboards): trace counts, errors, latency, volume, and feedback-score views.

Runtime compatibility was checked locally with FastAPI 0.166.0, Uvicorn 0.56.0, HTTPX 0.29.0, Pydantic 2.14.2, and Opik 2.2.138. Actual UI captures are in assets/api-monitoring; historical manual captures remain in assets/opik-ui-judge. Native judge cost/usage was not independently measured.
