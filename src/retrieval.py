from __future__ import annotations

import re
from typing import Any

from src.config import KB_VERSIONS, LabError, Paths
from src.storage import connect

# A bounded lexical bridge for this English corpus, not a translation model.
GLOSSARY = {
    "retur":"return", "pengembalian":"return", "kembalikan":"return", "dikembalikan":"return",
    "kemasan":"packaging", "kardus":"packaging", "kotak":"packaging", "asli":"original",
    "dipakai":"unused", "hari":"days", "lampu":"lamp", "aksesori":"accessories",
    "pengiriman":"delivery", "kirim":"delivery", "dikirim":"dispatch", "kurir":"carrier",
    "standar":"standard", "estimasi":"estimate", "kerja":"business", "diterima":"delivery",
    "paket":"parcel", "ekspres":"express", "rusak":"damaged", "garansi":"warranty",
}
STOPWORDS = {"the","a","an","and","or","for","is","it","my","to","of","with","in","saya","apa","apakah","yang","dan","di","ke","ini","itu","bisa","boleh","bagaimana","berapa","kapan","dari","tanpa","masih","sudah","belum","tidak"}


def normalize_query(query: str) -> str:
    tokens = re.findall(r"[a-z0-9]+", query.casefold())[:60]
    return " ".join(dict.fromkeys(GLOSSARY.get(t,t) for t in tokens if t not in STOPWORDS and len(t)>1))


def category_for(message: str) -> str:
    text = normalize_query(message)
    if re.search(r"\b(return|packaging|retur)\b", text):
        return "returns"
    if re.search(r"\b(delivery|shipping|carrier|dispatch|pengiriman)\b", text):
        return "delivery"
    return "orders" if re.search(r"\bORD-\d{4}\b",message,re.I) else "general"


def search(paths: Paths, query: str, kb_version: str, top_k: int = 3) -> dict[str, Any]:
    if kb_version not in KB_VERSIONS or type(top_k) is not int or not 1 <= top_k <= 5:
        raise LabError("Parameter retrieval tidak valid.")
    normalized = normalize_query(query)
    terms = normalized.split()[:24]
    fts = " OR ".join(f'"{term}"' for term in terms)
    category = category_for(query)
    category_filter = category if category in {"returns","delivery"} else None
    with connect(paths.app_db) as db:
        sql = "SELECT document_id,chunk_id,title,category,content,bm25(chunks) AS rank FROM chunks WHERE chunks MATCH ? AND kb_version=?"
        parameters: list[Any] = [fts,kb_version]
        if category_filter:
            sql += " AND category=?"
            parameters.append(category_filter)
        rows = db.execute(sql+" ORDER BY rank,chunk_id LIMIT ?", (*parameters,top_k)).fetchall() if fts else []
    return {"query":query,"normalized_query":normalized,"category_filter":category_filter,"kb_version":kb_version,"chunks":[dict(row) for row in rows],"document_ids":[row["document_id"] for row in rows],"score_kind":"SQLite FTS5 bm25; lower is better, not similarity probability"}


def inspect_index(paths: Paths, document_id: str) -> list[dict[str, Any]]:
    with connect(paths.app_db) as db:
        return [{"kb_version":version,"stored_documents":db.execute("SELECT count(*) FROM documents WHERE document_id=? AND kb_version=?",(document_id,version)).fetchone()[0],"indexed_chunks":db.execute("SELECT count(*) FROM chunks WHERE document_id=? AND kb_version=?",(document_id,version)).fetchone()[0]} for version in KB_VERSIONS]
