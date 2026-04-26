"""요청/응답 흐름 조율. Module A의 핵심 오케스트레이터.

요청: API 식별 → stream:false 강제 → 텍스트 추출 → 캐시 조회 →
      [MISS] B 탐지 → C 토크나이즈 → 치환 → 캐시 저장 → JSON 재조립

응답: JSON 파싱 → 텍스트 추출 → C lookup → 원본 복원 → JSON 재조립
"""
from __future__ import annotations

import json
import re
import time
import uuid

from mitmproxy import http

from agentguard import detection, policy, tokenizer, turn_cache
from agentguard.events import emit
from agentguard.proxy.api_parser import (
    identify_api,
    extract_request_texts,
    extract_response_texts,
    set_by_path,
)

_started_at: dict[str, float] = {}


def process_request(flow: http.HTTPFlow, session_id: str) -> None:
    api = identify_api(flow.request)
    if not api:
        return

    request_id = uuid.uuid4().hex[:8]
    flow.metadata["agentguard_request_id"] = request_id
    flow.metadata["agentguard_api"] = api
    _started_at[request_id] = time.time()

    emit("request_start", request_id=request_id, provider=api, endpoint=flow.request.path)

    try:
        body = json.loads(flow.request.content)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        emit("error", request_id=request_id, module="pipeline", message=f"JSON parse: {e}")
        return

    # stream: false 강제 (방식 D)
    if body.get("stream"):
        body["stream"] = False

    path_text_pairs = extract_request_texts(body, api)
    if not path_text_pairs:
        flow.request.content = json.dumps(body, ensure_ascii=False).encode("utf-8")
        return

    # 캐시 HIT / MISS 분류
    path_to_masked: dict[int, str] = {}
    miss_indices: list[int] = []
    miss_texts: list[str] = []
    miss_hashes: list[str] = []

    for i, (path, text) in enumerate(path_text_pairs):
        h = turn_cache.hash_text(text)
        cached = turn_cache.get(session_id, h)
        if cached is not None:
            path_to_masked[i] = cached
            emit("cache_hit", request_id=request_id, hash=h[:8], direction="request")
        else:
            miss_indices.append(i)
            miss_texts.append(text)
            miss_hashes.append(h)
            emit("cache_miss", request_id=request_id, hash=h[:8], direction="request")

    if miss_texts:
        detect_result = detection.detect_batch(miss_texts, session_id)

        seen: set[tuple[str, str]] = set()
        items: list[dict] = []
        detected_types: set[str] = set()

        for h in miss_hashes:
            for d in detect_result["results"].get(h, {}).get("detections", []):
                key = (d["value"], d["type"])
                if key not in seen:
                    seen.add(key)
                    items.append({"value": d["value"], "type_": d["type"]})
                detected_types.add(d["type"])

        policy.check_and_warn(body, detected_types, request_id)

        if items:
            tok_result = tokenizer.tokenize_batch(items, session_id)
            real_to_fake: dict[tuple[str, str], str] = {
                (r["value"], r["type_"]): r["fake"] for r in tok_result
            }
        else:
            real_to_fake = {}

        for idx, text, h in zip(miss_indices, miss_texts, miss_hashes):
            detections_list = detect_result["results"].get(h, {}).get("detections", [])

            if not detections_list:
                path_to_masked[idx] = text
                turn_cache.put(session_id, h, text)
                continue

            type_summary = ",".join(sorted({d["type"] for d in detections_list}))
            emit("detection", request_id=request_id, type=type_summary, count=len(detections_list))

            masked = text
            for d in sorted(detections_list, key=lambda x: x["start"], reverse=True):
                fake = real_to_fake.get((d["value"], d["type"]))
                if fake is None:
                    continue
                masked = masked[:d["start"]] + fake + masked[d["end"]:]
                emit("tokenize", request_id=request_id, type=d["type"], fake_preview=fake[:12])

            path_to_masked[idx] = masked
            turn_cache.put(session_id, h, masked)
            emit("text_pair", request_id=request_id, direction="outgoing",
                 original=text, transformed=masked)

    for i, (path, _) in enumerate(path_text_pairs):
        if i in path_to_masked:
            set_by_path(body, path, path_to_masked[i])

    new_content = json.dumps(body, ensure_ascii=False).encode("utf-8")
    flow.request.content = new_content
    emit("request_sent", request_id=request_id, body_size=len(new_content))


def process_response(flow: http.HTTPFlow, session_id: str) -> None:
    request_id = flow.metadata.get("agentguard_request_id")
    if request_id is None:
        return

    api = flow.metadata.get("agentguard_api", "")
    started = _started_at.pop(request_id, time.time())
    latency_ms = int((time.time() - started) * 1000)

    body_size = len(flow.response.content)
    emit("response_received", request_id=request_id, body_size=body_size, latency_ms=latency_ms)

    try:
        body = json.loads(flow.response.content)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        emit("error", request_id=request_id, module="pipeline", message=f"resp JSON parse: {e}")
        emit("request_done", request_id=request_id, total_ms=latency_ms)
        return

    path_text_pairs = extract_response_texts(body, api)
    if not path_text_pairs:
        emit("request_done", request_id=request_id, total_ms=latency_ms)
        return

    restored_total = 0
    for path, fake_text in path_text_pairs:
        real_text = _restore_text(fake_text, session_id, request_id)
        if real_text != fake_text:
            restored_total += 1
        set_by_path(body, path, real_text)
        if real_text != fake_text:
            emit("text_pair", request_id=request_id, direction="incoming",
                 original=fake_text, transformed=real_text)

    if restored_total:
        emit("restore", request_id=request_id, count=restored_total)

    flow.response.content = json.dumps(body, ensure_ascii=False).encode("utf-8")
    emit("request_done", request_id=request_id, total_ms=latency_ms)


def _restore_text(text: str, session_id: str, request_id: str) -> str:
    rows = tokenizer.restore_all_in_session(session_id)
    if not rows:
        return text

    out = text
    for row in sorted(rows, key=lambda r: -len(r["fake"])):
        fake = row["fake"]
        real = row["real"]

        if fake in out:
            out = out.replace(fake, real)
            continue

        if len(fake) < 6:
            continue

        flexible = r"[\s\-]*".join(re.escape(c) for c in fake)
        pattern = re.compile(flexible, re.IGNORECASE)
        new_out, n = pattern.subn(lambda _: real, out)
        if n > 0:
            out = new_out
        else:
            emit("restore_fail", request_id=request_id, fake_token=fake[:12])

    return out
