from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from src.config import BROKEN, HEALTHY, KB_VERSIONS, LabError, Paths, Settings


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    """UUIDv7 for stable Opik IDs, also on Python 3.11."""
    ms = int(time.time() * 1000)
    return str(uuid.UUID(int=(ms << 80) | (7 << 76) | (secrets.randbits(12) << 64)
                         | (2 << 62) | secrets.randbits(62)))


def redact(value: Any, settings: Settings = Settings()) -> Any:
    if isinstance(value, dict):
        return {k: "[REDACTED]" if re.search(r"api.?key|token$|password|authorization|email|phone|address|payment|secret", k, re.I)
                and k not in {"authorization_passed", "authorization_checked", "input_tokens", "output_tokens", "total_tokens", "prompt_tokens", "completion_tokens"}
                else redact(v, settings) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, settings) for v in value]
    if not isinstance(value, str):
        return value
    text = value
    for secret in (settings.api_key, settings.opik_api_key):
        if secret:
            text = text.replace(secret, "[REDACTED]")
    if re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}",text,re.I) or re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:T[0-9:.+Z-]+)?",text):
        return text
    text = re.sub(r"\bsk-[A-Za-z0-9_-]+", "[REDACTED_KEY]", text)
    text = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[REDACTED_EMAIL]", text)
    text = re.sub(r"(?<![\w.-])\+?\d[\d ()-]{8,}\d(?![\w.-])",
                  lambda match:"[REDACTED_PHONE]" if 10 <= len(re.sub(r"\D","",match.group())) <= 15 else match.group(),text)
    return text


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=20)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def setup(paths: Paths) -> dict[str, Any]:
    with connect(paths.app_db) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS customers(customer_id TEXT PRIMARY KEY, segment TEXT, active INTEGER);
        CREATE TABLE IF NOT EXISTS orders(order_id TEXT PRIMARY KEY, customer_id TEXT, status TEXT, updated_at TEXT);
        CREATE TABLE IF NOT EXISTS tickets(ticket_id TEXT PRIMARY KEY, customer_id TEXT, category TEXT, priority TEXT, summary TEXT);
        CREATE TABLE IF NOT EXISTS documents(document_id TEXT, kb_version TEXT, title TEXT, category TEXT, content TEXT, PRIMARY KEY(document_id,kb_version));
        CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5(document_id UNINDEXED, kb_version UNINDEXED, chunk_id UNINDEXED, title, category, content, tokenize='porter unicode61');
        """)
        if db.execute("SELECT value FROM state WHERE key='seed_version'").fetchone() is None:
            manifest = json.loads((paths.root / "data/corpus.json").read_text(encoding="utf-8"))
            for entry in manifest:
                content = (paths.root / "data/kb" / entry["file"]).read_text(encoding="utf-8")
                title = content.splitlines()[0].removeprefix("# ")
                for version in KB_VERSIONS:
                    db.execute("INSERT INTO documents VALUES(?,?,?,?,?)", (entry["document_id"],version,title,entry["category"],content))
                    if version == BROKEN and entry["document_id"] == "KB-RET-001":
                        continue
                    for i, paragraph in enumerate(content.split("\n\n")):
                        db.execute("INSERT INTO chunks VALUES(?,?,?,?,?,?)", (entry["document_id"], version, f"{entry['document_id']}:{i}",title,entry["category"],paragraph))
            db.executemany("INSERT INTO orders VALUES(?,?,?,?)", [
                ("ORD-1001","CUST-100","in transit","2026-08-19T09:00:00Z"),
                ("ORD-2002","CUST-200","delivered","2026-08-18T13:30:00Z"),
            ])
            db.executemany("INSERT INTO state VALUES(?,?)", [("seed_version","v3-1"),("active_kb",HEALTHY)])
        db.executemany("INSERT OR IGNORE INTO customers VALUES(?,?,?)",[("CUST-100","standard",1),("CUST-200","priority",1),("CUST-300","standard",0)])
        db.execute("INSERT OR IGNORE INTO orders VALUES(?,?,?,?)",("ORD-3003","CUST-100","processing","2026-08-20T02:00:00Z"))
    with connect(paths.telemetry_db) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS runs(run_id TEXT PRIMARY KEY, timestamp TEXT, environment TEXT, batch_id TEXT, category TEXT, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS outbox(run_id TEXT PRIMARY KEY, status TEXT NOT NULL, detail TEXT, trace_url TEXT);
        CREATE TABLE IF NOT EXISTS manifests(name TEXT PRIMARY KEY, path TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS export_jobs(job_id TEXT PRIMARY KEY, payload TEXT NOT NULL, status TEXT NOT NULL);
        """)
    paths.outputs.mkdir(parents=True, exist_ok=True)
    return {"status":"READY", "kb_version": active_kb(paths), "synthetic":True, "data_preserved":True}


def active_kb(paths: Paths) -> str:
    with connect(paths.app_db) as db:
        row = db.execute("SELECT value FROM state WHERE key='active_kb'").fetchone()
    if row is None:
        raise LabError("Jalankan python -m src.lab setup terlebih dahulu.")
    return row[0]


def activate_kb(paths: Paths, version: str) -> None:
    if version not in KB_VERSIONS:
        raise LabError("Versi KB tidak dikenal.")
    with connect(paths.app_db) as db:
        db.execute("UPDATE state SET value=? WHERE key='active_kb'", (version,))


def write_artifact(paths: Paths, group: str, payload: Any, latest: str | None = None) -> Path:
    target = paths.outputs / group / f"{new_id()}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    if latest:
        with connect(paths.telemetry_db) as db:
            db.execute("INSERT INTO manifests VALUES(?,?) ON CONFLICT(name) DO UPDATE SET path=excluded.path", (latest,str(target.relative_to(paths.root))))
    return target


def latest_artifact(paths: Paths, name: str) -> dict[str, Any]:
    with connect(paths.telemetry_db) as db:
        row = db.execute("SELECT path FROM manifests WHERE name=?", (name,)).fetchone()
    if row is None:
        raise LabError(f"Artifact belum ada: {name}. Jalankan langkah sebelumnya.")
    return json.loads((paths.root / row[0]).read_text(encoding="utf-8"))


def save_run(paths: Paths, run: dict[str, Any]) -> None:
    with connect(paths.telemetry_db) as db:
        db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?)", (run["run_id"],run["timestamp"],run["request"]["environment"],run["request"]["batch_id"],run["category"],json.dumps(run,ensure_ascii=False)))
        db.execute("INSERT INTO outbox(run_id,status) VALUES(?,'pending')", (run["run_id"],))
    write_artifact(paths,"runs",run)


def get_runs(paths: Paths, batch_id: str | None = None) -> list[dict[str, Any]]:
    with connect(paths.telemetry_db) as db:
        rows = db.execute("SELECT payload FROM runs" + (" WHERE batch_id=?" if batch_id else "") + " ORDER BY timestamp", (batch_id,) if batch_id else ()).fetchall()
    return [json.loads(row[0]) for row in rows]


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:16]
