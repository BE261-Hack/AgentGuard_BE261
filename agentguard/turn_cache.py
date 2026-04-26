"""Multi-turn LRU cache.

claude code는 매 요청에 전체 대화 히스토리를 보낸다 (Anthropic API stateless).
이전 턴 메시지는 동일하게 들어오므로 SHA-256 hash 기반 캐시로 즉시 반환.
원문은 저장하지 않고 치환 결과(masked)만 보관.
"""
from __future__ import annotations

import hashlib
from collections import OrderedDict
from threading import Lock
from time import time

MAX_PER_SESSION = 1000

_cache: dict[str, OrderedDict[str, dict]] = {}
_stats: dict[str, dict] = {}
_lock = Lock()


def hash_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def get(session_id: str, text_hash: str) -> str | None:
    with _lock:
        sess = _cache.get(session_id)
        if sess is None:
            _bump_miss(session_id)
            return None
        entry = sess.get(text_hash)
        if entry is None:
            _bump_miss(session_id)
            return None
        sess.move_to_end(text_hash)
        _bump_hit(session_id)
        return entry["transformed"]


def put(session_id: str, text_hash: str, transformed: str) -> None:
    with _lock:
        sess = _cache.setdefault(session_id, OrderedDict())
        sess[text_hash] = {"transformed": transformed, "created_at": int(time())}
        sess.move_to_end(text_hash)
        while len(sess) > MAX_PER_SESSION:
            sess.popitem(last=False)


def stats(session_id: str) -> dict:
    with _lock:
        s = _stats.get(session_id, {"hits": 0, "misses": 0})
        size = len(_cache.get(session_id, {}))
        total = s["hits"] + s["misses"]
        rate = s["hits"] / total if total > 0 else 0.0
        return {"hits": s["hits"], "misses": s["misses"], "size": size, "hit_rate": rate}


def clear(session_id: str) -> None:
    with _lock:
        _cache.pop(session_id, None)
        _stats.pop(session_id, None)


def _bump_hit(session_id: str) -> None:
    _stats.setdefault(session_id, {"hits": 0, "misses": 0})["hits"] += 1


def _bump_miss(session_id: str) -> None:
    _stats.setdefault(session_id, {"hits": 0, "misses": 0})["misses"] += 1
