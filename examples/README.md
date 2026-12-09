# Reading the Saved Examples

`live-comparison.json` contains actual Northstar v4 development responses and judge results from 9 December 2026. The agent used `gpt-6-luna`; the judge used `gpt-6.1-sol`. These are observed configurations, not required model choices or guaranteed outcomes. All ten score attachments were read back from Opik. No API key, endpoint secret, or customer data is included.

The development labels were integration fixtures authored by the implementation assistant, not independently collected participant judgments. Do not use these runs to claim human/judge calibration accuracy.

## A useful judge failure to discuss

In `order-clock`, the customer asks whether the estimate starts when they order. Both versions explicitly say it starts at carrier acceptance instead. The baseline judge assigned 1 because it also expected a delivery window; the improved judge assigned 2 without requiring that unrequested detail.

The rubric says to judge the details actually requested. This difference is evidence of inconsistent judge interpretation, not convincing evidence that the prompt improved clarity. A learner can reasonably challenge the baseline judgment and explain why. The numerical increase alone must not become the conclusion.

Ask students to inspect the actual responses and reasons, write their own score before viewing the saved judge result, and propose how they would validate a clarified rubric on held-out cases. Do not change labels or repeat calls merely to get matching scores.

## Outage teaching

Use `outage.md` for explicit failure fixtures and `project/data/practice.json` for the three simple clarity examples. Saved artifacts teach reading and interpretation; they do not establish a learner's own live connection. If using these during class, record that they are instructor-provided development evidence.
