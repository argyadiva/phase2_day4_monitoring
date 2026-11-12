import os

import pytest

from src.config import Paths, load_settings
from src.lab import main


@pytest.mark.live
def test_live_provider_and_opik_smoke():
    if os.environ.get("RUN_LIVE_TESTS") != "1":
        pytest.skip("Set RUN_LIVE_TESTS=1 to authorize a bounded billable smoke run.")
    settings = load_settings(Paths())
    settings.require_model()
    settings.require_opik()
    assert main(["check"]) == 0
