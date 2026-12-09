from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid6 import uuid7

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]


class LabError(Exception):
    """A safe error message for students; never include provider payloads."""


@dataclass(frozen=True)
class Settings:
    api_key: str = field(default="", repr=False)
    agent_model: str = ""
    judge_model: str = ""
    base_url: str | None = None
    opik_api_key: str = field(default="", repr=False)
    workspace: str = ""
    project: str = ""

    def require_model(self, judge: bool = False) -> None:
        if not self.api_key or not (self.judge_model if judge else self.agent_model):
            raise LabError("Set API_KEY and " + ("JUDGE_MODEL" if judge else "AGENT_MODEL"))

    def require_opik(self) -> None:
        if not all((self.opik_api_key, self.workspace, self.project)):
            raise LabError("Set OPIK_API_KEY, OPIK_WORKSPACE, and OPIK_PROJECT_NAME")


def settings() -> Settings:
    own = dotenv_values(ROOT / ".env")

    def get(name: str) -> str:
        return str(os.environ.get(name, own.get(name) or "")).strip()

    return Settings(get("API_KEY"), get("AGENT_MODEL"), get("JUDGE_MODEL"),
                    get("API_BASE_URL") or None, get("OPIK_API_KEY"),
                    get("OPIK_WORKSPACE"), get("OPIK_PROJECT_NAME"))


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def uid() -> str:
    # Opik requires UUIDv7 IDs for traces and spans (including caller-chosen IDs).
    return str(uuid7())


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def save(folder: str, value: Any) -> Path:
    path = ROOT / "outputs" / folder / f"{uid()}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    # Unique, immutable evidence; do not replace a previous run or human label.
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, ensure_ascii=False)
    return path


def model_client(config: Settings) -> Any:
    from openai import OpenAI
    return OpenAI(api_key=config.api_key, base_url=config.base_url,
                  timeout=45, max_retries=0)


def usage(response: Any) -> dict[str, int | None]:
    value = getattr(response, "usage", None)
    return {key: getattr(value, key, None) for key in ("input_tokens", "output_tokens")}
