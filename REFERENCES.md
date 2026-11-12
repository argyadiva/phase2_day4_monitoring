# Implementation references

Official sources consulted on 3 November 2026. Installed SDK signatures were also inspected locally; documentation review alone does not verify cloud/account availability.

- [OpenAI function calling](https://developers.openai.com/api/docs/guides/function-calling): Responses loop, strict tool schemas, function call/output correlation, sequential calls.
- [OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs): structured semantic judge output, refusal/invalid-output handling.
- [Opik trace/span SDK](https://www.comet.com/docs/opik/python-sdk-reference/Opik.html): explicit timestamps, metadata, usage, feedback, flush result, and project lookup.
- [Opik experiment objects](https://www.comet.com/docs/opik/python-sdk-reference/Objects/Experiment.html): linking saved execution traces with dataset items instead of repeating inference.
- [Opik experiments REST facade](https://www.comet.com/docs/opik/python-sdk-reference/rest_api/clients/experiments.html): application-owned stable experiment-item IDs for retryable publishing.

This is a synthetic educational application, not a vendor-provided agent, production authentication implementation, native Opik alert importer, or certification of model quality. SDK/model versions, pricing, and UI may change. The glossary, required policy-document contract, scoring rubric, window, and threshold are lab design choices.
