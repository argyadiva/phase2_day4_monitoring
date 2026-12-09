"""Complete participant README step 4. Agent results are saved before publish()."""
from typing import Any


def publish(run: dict[str, Any], settings: Any) -> dict[str, Any]:
    # TODO 1: obtain an Opik client using src.telemetry.make_client(settings).
    # TODO 2: create one root trace with id=run['trace_id'].
    # TODO 3: create two child spans from run['spans']; preserve recorded timing.
    # TODO 4: flush, read the trace back, and close the client in finally.
    # Follow project/README.md; verified=True requires a server readback.
    return {"status": "NOT_INSTRUMENTED", "verified": False,
            "trace_id": run["trace_id"]}
