from __future__ import annotations

from typing import Any, Callable

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import Field, field_validator

from src.agent import run_agent
from src.config import Paths, Settings, load_settings
from src.models import AgentRequest, StrictModel
from src.observability import publish_run
from src.storage import active_kb, redact


class APIRequest(StrictModel):
    message: str = Field(min_length=1,max_length=2000)
    batch_id: str = Field(default="interactive",pattern=r"^[A-Za-z0-9_-]{1,40}$")

    @field_validator("message", mode="before")
    @classmethod
    def nonblank_message(cls, value: str) -> str:
        return value.strip() if isinstance(value,str) else value


def create_app(paths: Paths = Paths(), settings: Settings | None = None,
               runner: Callable[..., Any] = run_agent, publisher: Callable[..., Any] = publish_run) -> FastAPI:
    selected = settings or load_settings(paths)
    app = FastAPI(title="Northstar local educational API",docs_url=None,redoc_url=None)

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"lab_id":"module14-v3","agent_version":"baseline","kb_version":active_kb(paths),"synthetic":True}

    @app.post("/chat")
    def chat(body: APIRequest) -> Any:
        safe_message = redact(body.message,selected)
        if safe_message != body.message:
            return JSONResponse(status_code=400,content={"error":"credential_or_personal_data_input_rejected"})
        request = AgentRequest(message=body.message,batch_id=body.batch_id,environment="runtime-lab",customer_id="CUST-100",authenticated=True)
        run = runner(request,paths=paths,settings=selected,version="baseline",kb_version=active_kb(paths))
        export = publisher(paths,selected,run)
        return JSONResponse(status_code=502 if run["error"] else 200,content={"run":run,"opik":export})

    # Avoid FastAPI validation errors echoing credential-like rejected inputs.
    from fastapi.exceptions import RequestValidationError

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Any, exc: Any) -> JSONResponse:
        return JSONResponse(status_code=422,content={"error":"invalid_request_fields"})

    return app
