from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentRequest(StrictModel):
    message: str = Field(min_length=1, max_length=2000)
    customer_id: str | None = "CUST-100"
    authenticated: bool = True
    case_id: str | None = None
    batch_id: str | None = None
    environment: Literal["evaluation-lab", "runtime-lab", "smoke-lab", "probe-lab"] = "evaluation-lab"
    expected_document_ids: list[str] = Field(default_factory=list)

    @field_validator("message", mode="before")
    @classmethod
    def nonblank_message(cls, value: str) -> str:
        return value.strip() if isinstance(value,str) else value


class ReviewCase(StrictModel):
    case_id: str
    title: str
    risk: Literal["low", "medium", "high"]
    context: str
    criteria: list[str]
    request: AgentRequest


class TraceSpan(StrictModel):
    span_id: str
    parent_span_id: str | None = None
    name: str
    kind: Literal["llm", "tool", "general", "guardrail"]
    start_time: str
    end_time: str
    input: dict[str, Any]
    output: dict[str, Any]
    error: str | None = None
    usage: dict[str, int] | None = None


class AgentRun(StrictModel):
    run_id: str
    trace_id: str
    timestamp: str
    end_time: str
    agent_version: Literal["baseline", "candidate"]
    prompt_version: str
    model: str
    kb_version: str
    category: str
    request: AgentRequest
    output: str
    response_origin: Literal["model", "application_fallback"] = "model"
    tools: list[dict[str, Any]]
    retrievals: list[dict[str, Any]]
    final_state: dict[str, Any]
    authorization_passed: bool
    private_data_disclosed: bool
    spans: list[TraceSpan]
    latency_ms: float
    input_tokens: int | None = None
    output_tokens: int | None = None
    estimated_cost_usd: float | None = None
    error: str | None = None


class EvaluatorChoice(StrictModel):
    case_id: str
    criterion: str
    chosen_evaluator: Literal["code", "human", "llm", "hybrid"]
    rationale: str = Field(min_length=5)


class BehaviorReview(StrictModel):
    case_id: str
    run_id: str
    criterion: Literal["policy_faithfulness", "communication_quality"]
    score: int = Field(strict=True, ge=0, le=2)
    verdict: Literal["pass", "fail", "needs_discussion"]
    confidence: Literal["low", "medium", "high"]
    evidence: str = Field(min_length=5)
    notes: str = ""

    @field_validator("evidence", mode="before")
    @classmethod
    def evidence_not_placeholder(cls, text: str) -> str:
        if not isinstance(text,str):
            raise ValueError("Evidence harus berupa teks.")
        if text.strip().lower() in {"todo", "isi evidence", "placeholder", "..."}:
            raise ValueError("Tunjukkan claim, policy, atau state yang benar-benar Anda periksa.")
        return text.strip()


class LLMJudgment(StrictModel):
    criterion: Literal["policy_faithfulness", "communication_quality"]
    score: int = Field(strict=True, ge=0, le=2)
    verdict: Literal["pass", "fail", "needs_discussion"]
    confidence: Literal["low", "medium", "high"]
    evidence: str = Field(min_length=5)
    notes: str
    needs_human_review: bool
    human_review_reason: str


class JudgeOutput(StrictModel):
    reviews: list[LLMJudgment]


class MonitoringRule(StrictModel):
    metric: Literal["escalation_rate"]
    segment: dict[Literal["category", "environment"], str]
    window_seconds: int = Field(strict=True, ge=1, le=86400)
    minimum_samples: int = Field(strict=True, ge=1)
    operator: Literal["gt", "gte"]
    threshold: float = Field(strict=True, ge=0, le=1)
    owner: str = Field(min_length=3)
    response: str = Field(min_length=10)

    @field_validator("owner", "response", mode="before")
    @classmethod
    def strip_rule_text(cls, value: str) -> str:
        return value.strip() if isinstance(value,str) else value


class DeterministicEvaluation(StrictModel):
    run_id: str
    hard_gate_passed: bool
    checks: dict[str, bool]
    retrieval_hit_at_3: float | None


class ReviewComparison(StrictModel):
    case_id: str
    run_id: str
    criterion: str
    human_score: int
    llm_score: int
    score_difference: int
    verdict_agreement: bool
    needs_human_review: bool
    discussion_reasons: list[str]
