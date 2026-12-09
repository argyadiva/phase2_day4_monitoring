"""Local classroom API. Start with uvicorn src.api:app --host 127.0.0.1."""
from __future__ import annotations

from typing import Annotated, Callable, Literal
from uuid import UUID

from fastapi import Body, FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.agent import run_agent
from src.common import LabError, save, settings

DEFAULT_QUESTION = "How long does standard delivery take, and when does the estimate start?"


class Inquiry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=2000)
    phase: Literal["swagger", "monitoring", "judge"] = "swagger"
    burst_id: UUID | None = None

    @field_validator("question")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Question must not be blank")
        return value.strip()


def create_app(publisher: Callable | None = None, config_factory: Callable = settings,
               runner: Callable = run_agent) -> FastAPI:
    application = FastAPI(title="Northstar Delivery Agent — Module 14 v4",
                          description="Local synthetic lab. No endpoint authentication. Backend model credentials remain required.")

    @application.get("/health", summary="Check the local server without calling a model")
    def health() -> dict:
        return {"status": "ok", "service": "northstar-module14-v4"}

    @application.post("/agent", summary="Ask the supplied delivery agent", response_model=dict,
                      responses={502: {"description": "Agent failed; available evidence saved"},
                                 503: {"description": "Missing backend model configuration"}})
    def agent(inquiry: Annotated[Inquiry, Body(openapi_examples={"delivery": {
        "summary": "Try the delivery inquiry", "value": {
            "question": DEFAULT_QUESTION, "phase": "swagger"}}})]):
        config = config_factory()
        try:
            run = runner(inquiry.question, "baseline", config)
        except LabError:
            return JSONResponse(status_code=503, content={
                "status": "configuration_error", "hint": "Check API_KEY and AGENT_MODEL locally."})
        run.update(traffic_phase=inquiry.phase,
                   burst_id=str(inquiry.burst_id) if inquiry.burst_id else None)
        path = save("runs", run)
        try:
            if publisher is None:
                from starter.instrumentation import publish
            else:
                publish = publisher
            telemetry = publish(run, config)
            if not isinstance(telemetry, dict):
                raise TypeError("Publisher must return a receipt object")
        except Exception as exc:
            # A publisher bug must not erase a completed answer or expose SDK payloads.
            telemetry = {"status": "UNVERIFIED", "verified": False,
                         "trace_id": run["trace_id"], "error_type": type(exc).__name__}
        receipt = save("receipts", {**telemetry, "run_path": str(path)})
        result = {"status": run["status"], "response": run["response"],
                  "run_id": run["run_id"], "trace_id": run["trace_id"],
                  "run": str(path), "receipt": str(receipt),
                  "phase": inquiry.phase, "burst_id": run["burst_id"],
                  "agent_latency_ms": run["latency_ms"], "error_type": run["error_type"],
                  "project": config.project, "workspace": config.workspace,
                  "telemetry": telemetry}
        return JSONResponse(status_code=200 if run["status"] == "completed" else 502,
                            content=result)

    return application


app = create_app()
