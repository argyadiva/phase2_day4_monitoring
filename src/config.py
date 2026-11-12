from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from dotenv import dotenv_values

PROJECT_ROOT = Path(__file__).resolve().parents[1]
HEALTHY = "kb-2026-10-01"
BROKEN = "kb-2026-10-02"
KB_VERSIONS = (HEALTHY, BROKEN)


class LabError(Exception):
    """User-facing error with no provider payload or credential attached."""


@dataclass(frozen=True)
class Paths:
    root: Path = PROJECT_ROOT

    @property
    def app_db(self) -> Path:
        return self.root / "data/customer_service.db"

    @property
    def telemetry_db(self) -> Path:
        return self.root / "data/telemetry.db"

    @property
    def outputs(self) -> Path:
        return self.root / "outputs"


@dataclass(frozen=True)
class Settings:
    api_key: str = field(default="", repr=False)
    agent_model: str = ""
    judge_model: str = ""
    base_url: str | None = None
    opik_api_key: str = field(default="", repr=False)
    opik_workspace: str = ""
    opik_project: str = ""
    input_rate: float | None = None
    output_rate: float | None = None

    def require_model(self, judge: bool = False) -> None:
        missing = []
        if not self.api_key:
            missing.append("API_KEY")
        if not (self.judge_model if judge else self.agent_model):
            missing.append("JUDGE_MODEL" if judge else "AGENT_MODEL")
        if missing:
            raise LabError("Isi .env project ini: " + ", ".join(missing))

    def require_opik(self) -> None:
        if not all((self.opik_api_key, self.opik_workspace, self.opik_project)):
            raise LabError("Isi OPIK_API_KEY, OPIK_WORKSPACE, dan OPIK_PROJECT_NAME di .env project ini.")


def load_settings(paths: Paths = Paths()) -> Settings:
    # Never discover a parent .env or mutate process-global environment variables.
    own = dotenv_values(paths.root / ".env")

    def value(key: str) -> str:
        return os.environ.get(key, own.get(key) or "").strip()

    def rate(key: str) -> float | None:
        raw = value(key)
        if not raw:
            return None
        try:
            number = float(raw)
        except ValueError:
            raise LabError(f"{key} harus berupa angka non-negatif.") from None
        if not 0 <= number < float("inf"):
            raise LabError(f"{key} harus berupa angka non-negatif.")
        return number

    base_url = value("API_BASE_URL") or None
    if base_url:
        parsed = urlparse(base_url)
        if parsed.scheme not in {"http","https"} or not parsed.hostname or parsed.username or parsed.password:
            raise LabError("API_BASE_URL harus HTTP(S) base URL tanpa username/password.")
    return Settings(
        api_key=value("API_KEY"), agent_model=value("AGENT_MODEL"),
        judge_model=value("JUDGE_MODEL"), base_url=base_url,
        opik_api_key=value("OPIK_API_KEY"), opik_workspace=value("OPIK_WORKSPACE"),
        opik_project=value("OPIK_PROJECT_NAME"), input_rate=rate("INPUT_COST_PER_1M"),
        output_rate=rate("OUTPUT_COST_PER_1M"),
    )
