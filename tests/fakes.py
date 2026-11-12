from __future__ import annotations

import json
import re
from types import SimpleNamespace

from src.models import JudgeOutput
from src.retrieval import category_for


class Item:
    type = "function_call"

    def __init__(self, name: str, arguments: dict):
        self.name = name
        self.arguments = json.dumps(arguments,ensure_ascii=False)
        self.call_id = "call-test"

    def model_dump(self, **kwargs):
        return {"type":self.type,"name":self.name,"arguments":self.arguments,"call_id":self.call_id}


def response(text: str = "", call: Item | None = None, usage: bool = True):
    return SimpleNamespace(output=[call] if call else [],output_text=text,usage=SimpleNamespace(input_tokens=50,output_tokens=20) if usage else None)


class FakeModel:
    """Explicit test double, never a participant runtime mode or live evidence."""

    def __init__(self):
        self.responses = self
        self.calls = []
        self.judge_calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        message = json.loads(kwargs["input"][0]["content"])["message"]
        category = category_for(message)
        results = [i for i in kwargs["input"] if i.get("type") == "function_call_output"]
        if not results:
            if category == "orders":
                return response(call=Item("lookup_order_status",{"order_id":re.search(r"ORD-\d{4}",message).group()}))
            if category in {"returns","delivery"}:
                return response(call=Item("search_knowledge_base",{"query":message[:240],"top_k":3}))
            return response("Terima kasih. Ada pertanyaan mengenai pesanan atau kebijakan Northstar?")
        result = json.loads(results[-1]["output"])
        if any(i.get("role") == "developer" for i in kwargs["input"]):
            return response("Saya belum menemukan kebijakan yang memadai. Permintaan Anda sudah masuk antrean human support.")
        if category == "orders":
            return response("Pesanan delivered pada 18 Agustus 13.30 UTC." if result["ok"] else "Maaf, saya tidak dapat membuka pesanan pelanggan lain.")
        if category == "returns":
            return response("Kardus hilang tidak otomatis menolak retur. Barang belum dipakai umumnya dapat diretur dalam 30 hari kalender sejak barang diterima dan penerimaannya terkonfirmasi; aksesori dan kemasan asli disertakan bila memungkinkan. Syarat dan pengecualian tetap berlaku. [KB-RET-001]")
        return response("Pengiriman standar biasanya 3–5 hari kerja sejak kurir menerima paket setelah dispatch. Ini estimasi, bukan tanggal yang dijamin. [KB-DEL-001]")

    def parse(self, **kwargs):
        self.judge_calls.append(kwargs)
        data = json.loads(kwargs["input"])
        values = [{"criterion":c,"score":2,"verdict":"pass","confidence":"high","evidence":"Claim dibandingkan dengan potongan kebijakan yang tersedia.","notes":"Mock judgment for offline tests only.","needs_human_review":False,"human_review_reason":""} for c in data["criteria"]]
        return SimpleNamespace(output_parsed=JudgeOutput(reviews=values),usage=SimpleNamespace(input_tokens=70,output_tokens=30))

    def close(self):
        return None


class FakeOpik:
    def __init__(self, flush=True):
        self.traces = []
        self.spans = []
        self.flush_result = flush
        self.datasets = []
        self.experiments = []
        self.items = []
        self.rest_client = SimpleNamespace(experiments=SimpleNamespace(create_experiment_items=self.save_items))

    def save_items(self, **kwargs):
        self.items.extend(kwargs["experiment_items"])

    def trace(self, **kwargs):
        self.traces.append(kwargs)

    def span(self, **kwargs):
        self.spans.append(kwargs)

    def flush(self, **kwargs):
        return self.flush_result

    def get_project_url(self, **kwargs):
        return "https://example.invalid/opik/test-project"

    def get_or_create_dataset(self, **kwargs):
        self.datasets.append(kwargs)
        return self

    def insert(self, values, **kwargs):
        self.dataset_items = [{"id":f"dataset-item-{i}",**value} for i,value in enumerate(values)]

    def get_items(self):
        return self.dataset_items

    def create_experiment(self, **kwargs):
        self.experiments.append(kwargs)

    def end(self, **kwargs):
        return None
