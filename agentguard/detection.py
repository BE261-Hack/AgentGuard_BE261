"""agentguard.detection — agentguard.detector.detection의 pipeline 호환 래퍼.

pipeline.py가 `from agentguard import detection` 으로 임포트.
detect_batch 시그니처에 session_id 추가하고, 해시를 turn_cache와 동일한 SHA-256 전체로 통일.
"""
from __future__ import annotations

import hashlib

from agentguard.detector import detection as _det


def hash_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def detect(text: str) -> list[dict]:
    return _det.detect(text)


def detect_batch(texts: list[str], session_id: str) -> dict:
    """pipeline.py 호환 detect_batch.

    결과 키는 turn_cache.hash_text()와 동일한 SHA-256 전체 해시 사용.
    """
    results: dict[str, dict] = {}
    for text in texts:
        h = hash_text(text)
        detections = _det.detect(text)
        results[h] = {
            "text_preview": text[:80] + "…" if len(text) > 80 else text,
            "detections": detections,
            "count": len(detections),
            "types_found": sorted({d["type"] for d in detections}),
        }
    return {"session_id": session_id, "results": results}
