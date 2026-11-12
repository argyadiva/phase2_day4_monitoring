from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlparse

import httpx

from src.config import LabError, Paths
from src.monitoring import summarize
from src.storage import get_runs, write_artifact


def send_traffic(paths: Paths, batch_id: str, per_category: int, base_url: str = "http://127.0.0.1:8014", client: Any = None) -> dict[str, Any]:
    parsed = urlparse(base_url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1","localhost"} or parsed.username or parsed.password:
        raise LabError("Traffic lab hanya boleh menuju HTTP loopback lokal.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}",batch_id) or not 1 <= per_category <= 10:
        raise LabError("Batch ID harus sederhana dan per-category harus 1–10.")
    if get_runs(paths,batch_id):
        raise LabError("Batch ID sudah mempunyai evidence. Gunakan ID baru agar denominator tidak tercampur.")
    own = client is None
    selected = client or httpx.Client(base_url=base_url,timeout=240,follow_redirects=False,trust_env=False)
    results = []
    try:
        health = selected.get("/health")
        health.raise_for_status()
        if health.json().get("lab_id") != "module14-v3":
            raise LabError("Port ini bukan API Module 14 v3.")
        traffic = json.loads((paths.root/"data/traffic.json").read_text(encoding="utf-8"))
        for category in ("returns","delivery"):
            for message in traffic[category][:per_category]:
                response = selected.post("/chat",json={"message":message,"batch_id":batch_id})
                if response.status_code not in (200,502):
                    raise LabError("API menolak traffic; periksa local API sebelum batch baru.")
                payload = response.json()
                results.append(payload)
                if payload["run"]["error"]:
                    break
            if results and results[-1]["run"]["error"]:
                break
    except httpx.HTTPError:
        raise LabError("API lokal tidak dapat dijangkau/timeout. Jangan mengulang POST otomatis; periksa evidence dan gunakan batch ID baru.") from None
    finally:
        if own:
            selected.close()
    report = {"batch_id":batch_id,"requested":per_category*2,"received":len(results),"partial":len(results)!=per_category*2,"summary":summarize([r["run"] for r in results]),"runs":[{"run_id":r["run"]["run_id"],"trace_id":r["run"]["trace_id"],"opik":r["opik"]} for r in results]}
    target = write_artifact(paths,"traffic",report,f"traffic:{batch_id}")
    return {**report,"artifact":str(target.relative_to(paths.root))}
