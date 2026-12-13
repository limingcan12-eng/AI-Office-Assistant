"""Dify code-node adapter for source-linked extractive answers."""

import json


def main(result: list) -> dict:
    citations = []
    excerpts = []
    for item in result:
        if not isinstance(item, dict):
            continue
        text = str(item.get("content") or "").strip()
        metadata = item.get("metadata") or {}
        name = metadata.get("document_name") or item.get("title")
        if not text or not name:
            continue
        if (name, text) in excerpts:
            continue
        excerpts.append((name, text))
        citations.append({"title": name, "dataset_id": metadata.get("dataset_id"),
                          "document_id": metadata.get("document_id"), "segment_id": metadata.get("segment_id")})
        if len(excerpts) == 3:
            break
    response = "\n\n".join(f"[{i}] {text}（来源：{name}）" for i, (name, text) in enumerate(excerpts, 1))
    return {"answer": response or "当前知识库未找到足够证据，请补充资料或换一种问法。",
            "sources": json.dumps(citations, ensure_ascii=False),
            "status": "evidence_found" if citations else "no_evidence"}
