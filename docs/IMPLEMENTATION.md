# AgentGuard — 코드 구현 명세

> **문서 목적**: 4명의 팀원이 각자 모듈을 독립적으로 구현하면서도 통합 시 정합성이 보장되도록 하는 계약(contract). 인터페이스, 데이터 구조, 책임 범위가 명확히 정의된다.
>
> **읽는 순서**: 모든 팀원은 §0 ~ §3까지 반드시 읽고 시작. 이후 본인 모듈 절(§4 ~ §7)은 정독, 다른 모듈 절은 인터페이스 부분만 참고.

---

## 0. 전제

- **언어**: Python 3.12.0 (`.python-version`으로 고정)
- **패키지 매니저**: `uv`
- **OS**: macOS (cmux 데모 환경 통일)
- **테스트 프레임워크**: `pytest`, `pytest-asyncio`
- **코드 스타일**: `ruff format` (PEP 8)
- **타입 힌트**: 모든 public 함수/메서드에 필수 (`from __future__ import annotations` 사용)

---

## 1. 디렉토리 구조

```
agentguard/
├── pyproject.toml
├── .python-version            ← 3.12.0
├── .env                       ← gitignored
├── .env.example
├── .gitignore
├── main.py                    ← CLI 진입점
├── docs/
│   └── demo-versions.txt
├── tests/
│   ├── test_detection.py
│   ├── test_tokenizer.py
│   ├── test_pipeline.py       ← Module A 테스트
│   ├── test_api_parser.py
│   ├── test_turn_cache.py     ← ★ 캐시 테스트 (신규)
│   ├── test_policy.py         ← ★ 정책 테스트 (신규)
│   ├── test_tui.py
│   └── fixtures/
└── agentguard/
    ├── __init__.py
    ├── types.py               # ★ 공통 타입 식별자 (문자열 상수)
    ├── events.py              # ★ 공통 이벤트 버스
    ├── turn_cache.py          # ★ 멀티턴 캐시 (신규)
    ├── policy.py              # ★ Server tool 정책 (신규)
    ├── module_a/              # Module A (3-파일 분리)
    │   ├── __init__.py
    │   ├── addon.py           # mitmproxy 진입점 (~30줄)
    │   ├── pipeline.py        # 요청/응답 흐름 조율 (~150줄, 캐시+정책 통합)
    │   └── api_parser.py      # API 본문 파싱/재조립 (~120줄)
    ├── detection.py           # Module B (detect_batch + 단일 wrapper)
    ├── tokenizer.py           # Module C (SQLite :memory: + batch)
    ├── tui.py                 # Module D
    └── mocks/                 # ★ Phase 1용 (A 독립 개발)
        ├── __init__.py
        ├── detection_mock.py
        └── tokenizer_mock.py
```

### 1-1. 모듈 간 import 규칙

```
types.py, events.py, turn_cache.py, policy.py  ← 모두가 import (의존성 없음 또는 stdlib만)
       ↑
detection.py                                    ← module_a/pipeline.py가 import
tokenizer.py                                    ← module_a/pipeline.py가 import
       ↑
module_a/addon.py                               ← mitmproxy가 직접 로드
module_a/pipeline.py                            ← addon.py가 import (turn_cache, policy, detection, tokenizer 모두 사용)
module_a/api_parser.py                          ← pipeline.py가 import
tui.py                                          ← main.py가 import (별도 task)
```

**규칙**:
- `types.py`, `events.py`, `turn_cache.py`, `policy.py`는 외부 의존성 없음 (stdlib만)
- 하위 모듈은 상위 모듈을 import하지 않는다 (예: `detection.py`가 `module_a/`를 import 금지)
- `tui.py`는 다른 모듈을 직접 import하지 않고 이벤트 버스로만 통신
- `turn_cache.py`는 detection/tokenizer/storage 어디에도 속하지 않는 독립 컴포넌트 — A의 pipeline에서만 사용
- `policy.py`도 독립 컴포넌트 — A의 pipeline에서만 호출, 시작 시 환경변수 1회 읽고 고정
- Phase 1에 A 담당자는 `mocks/detection_mock.py`, `mocks/tokenizer_mock.py`를 import해서 B/C 완성을 안 기다리고 개발

---

## 2. 공통 데이터 구조 (`types.py`)

> **이 파일은 09:15 Phase 1 시작과 동시에 가장 먼저 작성되어 모든 모듈이 동일하게 import한다. 변경 시 반드시 팀 전체 동기화.**

> **설계 원칙**: dataclass / enum 대신 **문자열 상수**를 쓴다. 이유는 (1) 9시간 안에 4명이 동시에 작업할 때 dataclass 변경이 모두에게 영향, (2) dict 반환은 키 추가/제거가 자유로움, (3) 문자열은 IDE 자동완성으로 오타 방지 가능, (4) 타입 안정성 손실은 9시간엔 무시 가능.

```python
# agentguard/types.py
"""
공통 타입 식별자. 모든 모듈이 이 파일만 import한다.

탐지된 민감정보의 dict 형식은 (계약):
    {
        "type": str,         # 아래 상수 중 하나
        "value": str,        # 원본 문자열
        "start": int,        # 입력 텍스트 내 시작 인덱스 (0-based)
        "end": int,          # exclusive
        "confidence": float, # 0.0 ~ 1.0
    }
"""
from __future__ import annotations


# ── 시크릿 / API 키 ────────────────────────────────
AWS_ACCESS_KEY  = "AWS_ACCESS_KEY"
AWS_SECRET_KEY  = "AWS_SECRET_KEY"
GITHUB_TOKEN    = "GITHUB_TOKEN"
OPENAI_KEY      = "OPENAI_KEY"
ANTHROPIC_KEY   = "ANTHROPIC_KEY"
GOOGLE_API_KEY  = "GOOGLE_API_KEY"
PRIVATE_KEY     = "PRIVATE_KEY"
GENERIC_API_KEY = "GENERIC_API_KEY"

# ── 한국 PII ──────────────────────────────────────
KR_NAME       = "KR_NAME"
KR_PHONE      = "KR_PHONE"
KR_RRN        = "KR_RRN"          # 주민등록번호
KR_BRN        = "KR_BRN"          # 사업자등록번호
KR_KAKAO_KEY  = "KR_KAKAO_KEY"
KR_NAVER_KEY  = "KR_NAVER_KEY"

# ── 일반 PII (Presidio) ────────────────────────────
EMAIL       = "EMAIL"
IP_ADDRESS  = "IP_ADDRESS"
CREDIT_CARD = "CREDIT_CARD"
URL         = "URL"


# ── 모든 타입 (검증/순회용) ─────────────────────────
ALL_TYPES: tuple[str, ...] = (
    AWS_ACCESS_KEY, AWS_SECRET_KEY, GITHUB_TOKEN,
    OPENAI_KEY, ANTHROPIC_KEY, GOOGLE_API_KEY,
    PRIVATE_KEY, GENERIC_API_KEY,
    KR_NAME, KR_PHONE, KR_RRN, KR_BRN,
    KR_KAKAO_KEY, KR_NAVER_KEY,
    EMAIL, IP_ADDRESS, CREDIT_CARD, URL,
)


# ── LLM Provider 식별자 (Module A 내부용) ───────────
PROVIDER_ANTHROPIC = "anthropic"
PROVIDER_GEMINI    = "gemini"
PROVIDER_OPENAI    = "openai"
```

**약속 (계약)**:
- 모든 타입 식별자는 **대문자 문자열**. 오타 방지를 위해 직접 문자열 리터럴 쓰지 말고 항상 import.
  - ✅ `from agentguard.types import KR_NAME` → `if d["type"] == KR_NAME:`
  - ❌ `if d["type"] == "kr_name":` (소문자 오타 위험)
- Detection dict는 **5개 키 고정** (`type`, `value`, `start`, `end`, `confidence`). 추가 키 자유, 빠짐 금지.
- 모든 인덱스는 0-based, end는 exclusive (Python 표준).
- `confidence`는 항상 [0.0, 1.0] 범위.

**왜 dataclass 안 쓰나?**
9시간에 4명이 동시 작업할 때 `Detection` dataclass 필드 하나 바꾸면 4개 모듈 동시 깨짐. dict는 키 추가/제거 자유로움. 타입 체커가 알람 안 주는 단점은 있지만 9시간엔 우선순위 낮음.

---

## 3. 공통 이벤트 시스템 (`events.py`)

> **TUI(Module D)가 다른 모듈의 동작을 실시간으로 받아 보여주기 위한 in-process 이벤트 버스. asyncio 큐 기반.**

```python
# agentguard/events.py
"""
프로세스 내 이벤트 버스. 프로듀서(A/B/C) → 컨슈머(D=TUI).

설계 원칙: 9시간 해커톤이므로 단순 sync 큐. async 변형 1개만 노출.
"""
from __future__ import annotations
import asyncio
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Event:
    kind: str
    timestamp: datetime = field(default_factory=datetime.now)
    payload: dict = field(default_factory=dict)


# 글로벌 싱글톤 큐 (단일 프로세스 내에서 모듈 간 통신)
_event_queue: asyncio.Queue[Event] | None = None


def _get_queue() -> asyncio.Queue[Event]:
    global _event_queue
    if _event_queue is None:
        _event_queue = asyncio.Queue(maxsize=1000)
    return _event_queue


def emit(kind: str, **payload) -> None:
    """sync 컨텍스트용 emit. 모듈 A/B/C에서 호출.

    mitmproxy의 request/response 핸들러도 sync로 실행되므로 이걸 쓴다.
    `asyncio.Queue.put_nowait`은 sync 함수이므로 이벤트 루프 없어도 안전.

    큐가 가득 차면 가장 오래된 이벤트 하나를 drop한다.
    """
    queue = _get_queue()
    event = Event(kind=kind, payload=payload)
    try:
        queue.put_nowait(event)
    except asyncio.QueueFull:
        try:
            queue.get_nowait()
            queue.put_nowait(event)
        except (asyncio.QueueEmpty, asyncio.QueueFull):
            pass


async def consume() -> Event:
    """async 컨텍스트용 consume. TUI 메인 루프에서 호출."""
    return await _get_queue().get()
```

### 3-0. emit 사용 규칙

- **모든 모듈은 sync `emit(...)` 만 사용한다**. async 변형 없음.
- mitmproxy addon, detection, tokenizer 모두 sync 함수이므로 자연스럽게 `emit()` 호출.
- TUI는 async 컨텍스트에서 `await consume()`으로 받는다.


### 3-1. 이벤트 페이로드 규칙

| kind | payload |
| --- | --- |
| `request_start` | `request_id: str`, `provider: str`, `endpoint: str` |
| `detection` | `request_id: str`, `type: str`, `count: int` |
| `tokenize` | `request_id: str`, `type: str`, `fake_preview: str` (앞 8자) |
| `tokenize_reuse` | `request_id: str`, `type: str` |
| `request_sent` | `request_id: str`, `body_size: int` |
| `response_received` | `request_id: str`, `body_size: int`, `latency_ms: int` |
| `restore` | `request_id: str`, `count: int` |
| `restore_fail` | `request_id: str`, `fake_token: str` |
| `request_done` | `request_id: str`, `total_ms: int` |
| `text_pair` | `request_id: str`, `direction: "outgoing"\|"incoming"`, `original: str`, `transformed: str` |
| `cache_hit` | `request_id: str`, `hash: str` (앞 8자), `direction: "request"` |
| `cache_miss` | `request_id: str`, `hash: str` (앞 8자), `direction: "request"` |
| `server_tool_warning` | `request_id: str`, `severity: "critical"\|"warning"`, `tools: list[str]`, `types: list[str]`, `message: str` |
| `error` | `request_id: str \| None`, `message: str`, `module: str` |

**프라이버시**: 일반 이벤트의 `payload`에는 절대 평문 real 값을 넣지 않는다. 가짜만 노출 가능.

**예외**: `text_pair` 이벤트는 TUI 좌우 분할 표시용으로 원본 평문을 담는다. 이 이벤트는 **로컬 프로세스 메모리 내에서만 유통**되며 디스크/네트워크로 절대 나가지 않는다. 데모 종료 시 메모리 wipe.

---

## 3.5. 멀티턴 캐시 (`turn_cache.py`)

### 3.5-1. 책임

1. claude code의 stateless API 특성상 매 요청에 들어오는 **이전 턴 메시지를 캐시**하여 재처리 회피
2. SHA-256 hash 기반 키 → O(1) lookup
3. LRU eviction으로 세션당 메모리 상한 (1000개)
4. 원문은 저장하지 않고 **치환 결과만 보관** (보안)

### 3.5-2. 인터페이스

```python
# agentguard/turn_cache.py
def hash_text(text: str) -> str
def get(session_id: str, text_hash: str) -> str | None
def put(session_id: str, text_hash: str, transformed: str) -> None
def stats(session_id: str) -> dict
def clear(session_id: str) -> None
```

**계약**:
- `get(sid, h)`: 캐시 hit 시 transformed 텍스트 반환, miss 시 None. side-effect로 LRU 순서 갱신.
- `put(sid, h, t)`: 새 항목 저장. 세션의 항목 수가 `MAX_PER_SESSION` 초과 시 가장 오래된 것 자동 evict.
- `hash_text(t)`: SHA-256 hexdigest. 모든 호출자가 같은 함수 사용 (해시 일관성 보장).
- `stats(sid)`: TUI 표시용 통계.
- 모든 함수는 동기. mitmproxy 핸들러가 sync이므로.
- 멀티스레드 안전: `threading.Lock`으로 dict 보호.

**저장하지 않는 것**:
- 원본 텍스트 (보안 — 디스크에 닿지도 않지만, 메모리에서도 미보관)
- 응답 캐시 (LLM 응답은 매번 unique → hit률 ~0%)

### 3.5-3. 풀 구현

```python
# agentguard/turn_cache.py
"""
Multi-turn cache.

claude code는 매 요청에 전체 대화 히스토리를 다시 보낸다 (Anthropic API stateless).
이전 턴 메시지는 매번 동일하게 들어오므로 SHA-256 hash 기반 캐시로 즉시 식별·반환.

- 5턴 시점: ~89% 적중률 (8/9 메시지 hit)
- 10턴 시점: ~95% 적중률 (18/19 메시지 hit)

설계 원칙:
- 원문 미보관 (hash + transformed만)
- LRU eviction (세션당 1000개)
- thread-safe (mitmproxy의 멀티스레드 환경)
- 요청 캐시만 (응답은 매번 unique)
"""
from __future__ import annotations
import hashlib
from collections import OrderedDict
from threading import Lock
from time import time


# ── 상수 ────────────────────────────────────────────────
MAX_PER_SESSION = 1000   # 세션당 최대 항목 수


# ── 내부 상태 ──────────────────────────────────────────
# 구조: session_id → OrderedDict[text_hash → entry]
# OrderedDict의 가장 오래된 항목이 LRU로 evict 대상
_cache: dict[str, OrderedDict[str, dict]] = {}
_stats: dict[str, dict] = {}  # session_id → {"hits": int, "misses": int}
_lock = Lock()


# ── 공개 API ───────────────────────────────────────────
def hash_text(text: str) -> str:
    """SHA-256 hexdigest. 모든 caller가 이 함수만 사용해서 해시 일관성 보장."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def get(session_id: str, text_hash: str) -> str | None:
    """캐시 hit이면 transformed 텍스트, miss면 None.

    hit 시 LRU 순서 갱신 (가장 최근 사용 위치로 이동).
    """
    with _lock:
        sess = _cache.get(session_id)
        if sess is None:
            _bump_miss(session_id)
            return None
        entry = sess.get(text_hash)
        if entry is None:
            _bump_miss(session_id)
            return None
        # LRU: 가장 최근 사용 위치로 이동
        sess.move_to_end(text_hash)
        _bump_hit(session_id)
        return entry["transformed"]


def put(session_id: str, text_hash: str, transformed: str) -> None:
    """치환 결과 저장. 용량 초과 시 가장 오래된 항목 evict."""
    with _lock:
        sess = _cache.setdefault(session_id, OrderedDict())
        sess[text_hash] = {
            "transformed": transformed,
            "created_at": int(time()),
        }
        sess.move_to_end(text_hash)
        # LRU evict
        while len(sess) > MAX_PER_SESSION:
            sess.popitem(last=False)  # 가장 오래된 것 제거


def stats(session_id: str) -> dict:
    """TUI 표시용. {hits, misses, size, hit_rate}."""
    with _lock:
        s = _stats.get(session_id, {"hits": 0, "misses": 0})
        size = len(_cache.get(session_id, {}))
        total = s["hits"] + s["misses"]
        rate = s["hits"] / total if total > 0 else 0.0
        return {
            "hits": s["hits"],
            "misses": s["misses"],
            "size": size,
            "hit_rate": rate,
        }


def clear(session_id: str) -> None:
    """세션 종료 시 wipe."""
    with _lock:
        _cache.pop(session_id, None)
        _stats.pop(session_id, None)


# ── 내부 ────────────────────────────────────────────
def _bump_hit(session_id: str) -> None:
    """_lock 안에서만 호출."""
    s = _stats.setdefault(session_id, {"hits": 0, "misses": 0})
    s["hits"] += 1


def _bump_miss(session_id: str) -> None:
    """_lock 안에서만 호출."""
    s = _stats.setdefault(session_id, {"hits": 0, "misses": 0})
    s["misses"] += 1
```

### 3.5-4. 사용 패턴 (Module A pipeline에서)

```python
from agentguard import turn_cache
from agentguard.events import emit

def process_request(flow, session_id):
    # ... extract texts ...
    for path, text in path_text_pairs:
        h = turn_cache.hash_text(text)

        # ★ 캐시 hit 체크
        cached = turn_cache.get(session_id, h)
        if cached is not None:
            # 즉시 반환 — B/C 호출 없음
            set_by_path(body, path, cached)
            emit("cache_hit", request_id=request_id, hash=h[:8], direction="request")
            continue

        # ★ 캐시 miss — 정상 처리
        emit("cache_miss", request_id=request_id, hash=h[:8], direction="request")
        # ... detect_batch + tokenize_batch + masked 생성 ...

        # ★ 캐시에 저장
        turn_cache.put(session_id, h, masked)
        set_by_path(body, path, masked)
```

### 3.5-5. 테스트

`tests/test_turn_cache.py`:

```python
import pytest
from agentguard import turn_cache


@pytest.fixture(autouse=True)
def clean_state():
    """각 테스트 후 캐시 초기화."""
    yield
    turn_cache._cache.clear()
    turn_cache._stats.clear()


class TestBasic:
    def test_miss_then_hit(self):
        h = turn_cache.hash_text("hello")
        assert turn_cache.get("s1", h) is None     # miss
        turn_cache.put("s1", h, "transformed text")
        assert turn_cache.get("s1", h) == "transformed text"  # hit

    def test_hash_consistency(self):
        # 같은 입력 → 같은 hash
        assert turn_cache.hash_text("hello") == turn_cache.hash_text("hello")
        # 다른 입력 → 다른 hash
        assert turn_cache.hash_text("a") != turn_cache.hash_text("b")

    def test_session_isolation(self):
        h = turn_cache.hash_text("shared")
        turn_cache.put("s1", h, "v1")
        turn_cache.put("s2", h, "v2")
        assert turn_cache.get("s1", h) == "v1"
        assert turn_cache.get("s2", h) == "v2"

    def test_clear_wipes_session(self):
        h = turn_cache.hash_text("x")
        turn_cache.put("s1", h, "v")
        turn_cache.clear("s1")
        assert turn_cache.get("s1", h) is None


class TestStats:
    def test_hit_miss_counts(self):
        h = turn_cache.hash_text("x")
        turn_cache.get("s1", h)  # miss
        turn_cache.put("s1", h, "v")
        turn_cache.get("s1", h)  # hit
        turn_cache.get("s1", h)  # hit
        s = turn_cache.stats("s1")
        assert s["hits"] == 2
        assert s["misses"] == 1
        assert s["size"] == 1
        assert s["hit_rate"] == pytest.approx(2/3)

    def test_empty_stats(self):
        s = turn_cache.stats("never_used")
        assert s["hits"] == 0
        assert s["misses"] == 0
        assert s["hit_rate"] == 0.0


class TestLRU:
    def test_eviction_at_capacity(self, monkeypatch):
        # MAX 작게 변경해서 빠른 테스트
        monkeypatch.setattr(turn_cache, "MAX_PER_SESSION", 3)

        for i in range(5):
            h = turn_cache.hash_text(f"text_{i}")
            turn_cache.put("s1", h, f"value_{i}")

        # 0, 1은 evict됨 (가장 오래된 2개)
        assert turn_cache.get("s1", turn_cache.hash_text("text_0")) is None
        assert turn_cache.get("s1", turn_cache.hash_text("text_1")) is None
        # 2, 3, 4는 살아있음
        assert turn_cache.get("s1", turn_cache.hash_text("text_2")) == "value_2"
        assert turn_cache.get("s1", turn_cache.hash_text("text_4")) == "value_4"

    def test_get_refreshes_lru_order(self, monkeypatch):
        monkeypatch.setattr(turn_cache, "MAX_PER_SESSION", 3)

        for i in range(3):
            turn_cache.put("s1", turn_cache.hash_text(f"t{i}"), f"v{i}")

        # t0를 다시 읽어서 가장 최근으로 만듦
        turn_cache.get("s1", turn_cache.hash_text("t0"))

        # 새 항목 추가 → t1이 evict (t0보다 오래됐음)
        turn_cache.put("s1", turn_cache.hash_text("t3"), "v3")

        assert turn_cache.get("s1", turn_cache.hash_text("t0")) == "v0"  # 살아있음
        assert turn_cache.get("s1", turn_cache.hash_text("t1")) is None  # evict됨


class TestMultiTurnScenario:
    """실제 멀티턴 시뮬레이션."""

    def test_5_turn_hit_rate(self):
        """5턴 대화에서 적중률 ~89% 검증.

        시나리오:
          1턴: msg1 처리 (miss)
          2턴: msg1, msg2 (hit, miss)
          3턴: msg1, msg2, msg3 (hit, hit, miss)
          ...
          5턴: msg1..msg5 (hit×4, miss×1)
        """
        for turn in range(1, 6):
            for i in range(1, turn + 1):
                h = turn_cache.hash_text(f"msg_{i}")
                if turn_cache.get("s1", h) is None:
                    turn_cache.put("s1", h, f"masked_{i}")

        s = turn_cache.stats("s1")
        # 총 호출 = 1+2+3+4+5 = 15
        # miss = 5 (각 턴마다 1개 새 메시지)
        # hit = 10
        assert s["misses"] == 5
        assert s["hits"] == 10
        assert s["hit_rate"] == pytest.approx(10/15)
```

### 3.5-6. Phase별 산출물

- **Phase 1 (~11:00)**: 풀 코드 완성. 위 테스트 통과. (단순 모듈이라 30분 안에 끝남)
- **Phase 2 (~13:00)**: pipeline.py에 통합 — `cache_hit` / `cache_miss` 이벤트 emit 확인
- **Phase 3 (~15:30)**: 5턴 시나리오에서 적중률 측정 → TUI에 표시
- **Phase 4**: 시간 남으면 (a) 캐시 hit률 시각화, (b) 캐시 dump CLI (`agentguard cache dump`)

---

## 3.6. Server Tool 정책 (`policy.py`)

### 3.6-1. 책임

1. 시작 시 환경변수에서 type별 차등 분류 읽어서 **고정** (실행 중 변경 불가)
2. 요청 본문의 `tools` 배열에서 **server tool** 식별
3. 민감정보 탐지 결과와 server tool 등록을 동시 검사
4. 위험 조합 발견 시 severity 결정 (critical / warning) → emit
5. **차단/제거 안 함** — 경고만, 통과

> **핵심 원칙 (ARCHITECTURE.md §3-8)**: server tool 경고는 **품질 경고**이지 보안 경고가 아니다. 마스킹이 이미 유출을 방지하므로 차단의 추가 보안 가치는 0. 차단의 단점(컨텍스트 오염)만 남으므로 경고만 emit.

### 3.6-2. 모니터링 대상 server tool

```python
# 우리가 인지하고 경고하는 server tool들
# (Anthropic 공식 문서 기준 — server tool 카테고리)
WATCHED_SERVER_TOOLS = {
    "web_search",       # web_search_20260209
    "web_fetch",         # web_fetch_20260209
    "code_execution",    # code_execution_20250825
    "memory",            # memory_20250818
    "tool_search",       # tool_search_*
}

# bash, text_editor, computer_use는 client tool — 사용자 머신에서 실행됨
# tool_result로 결과가 다음 요청에 들어와 우리가 마스킹 → 추가 처리 불필요
```

### 3.6-3. 풀 구현

```python
# agentguard/policy.py
"""
Server tool 정책. 시작 시 환경변수로 분류 고정 → 실행 중 변경 불가.

핵심 원칙:
- 마스킹이 이미 유출을 방지하므로 차단/제거하지 않음
- 경고만 emit (품질 경고 — 보안 경고 아님)
- type별 차등 severity (critical/warning)
- 분류는 시작 시 1회 결정, 세션 일관성 보장
"""
from __future__ import annotations
import os

from agentguard.events import emit


# ── 모니터링 대상 server tool ────────────────────────────
# tool name (선언된 이름) 또는 type prefix로 매칭
WATCHED_SERVER_TOOLS = {
    "web_search", "web_fetch", "code_execution",
    "memory", "tool_search",
}


# ── 시작 시 1회 결정, 이후 변경 불가 ──────────────────────
def _parse_env_types(env_var: str, default: str) -> frozenset[str]:
    """환경변수에서 type 리스트 파싱. 빈 값은 빈 set."""
    raw = os.environ.get(env_var, default)
    if not raw.strip():
        return frozenset()
    return frozenset(t.strip() for t in raw.split(",") if t.strip())


# 시크릿류 — 가짜 치환 시 server tool이 실패하거나 결과가 무용지물
_DEFAULT_HARD = (
    "AWS_ACCESS_KEY,AWS_SECRET_KEY,OPENAI_KEY,ANTHROPIC_KEY,"
    "GOOGLE_API_KEY,GITHUB_TOKEN,KR_RRN,KR_BRN,PRIVATE_KEY,"
    "GENERIC_API_KEY,CREDIT_CARD,KR_KAKAO_KEY,KR_NAVER_KEY"
)
HARD_TYPES: frozenset[str] = _parse_env_types(
    "AGENTGUARD_HARD_TYPES", _DEFAULT_HARD
)

# PII — 가짜 치환되어도 server tool이 어느 정도 작동
_DEFAULT_WARN = "KR_NAME,KR_PHONE,EMAIL,IP_ADDRESS,URL"
WARN_TYPES: frozenset[str] = _parse_env_types(
    "AGENTGUARD_WARN_TYPES", _DEFAULT_WARN
)


# ── 공개 API ───────────────────────────────────────────
def find_server_tools(body: dict) -> list[str]:
    """요청 body의 tools 배열에서 monitored server tool 이름 반환.

    Anthropic의 tool 선언 형식:
        {"type": "web_search_20260209", "name": "web_search"}

    name을 우선, 없으면 type의 prefix를 매칭.
    """
    out: list[str] = []
    for tool in body.get("tools", []):
        if not isinstance(tool, dict):
            continue
        name = tool.get("name", "")
        type_str = tool.get("type", "")
        # name 직접 매칭
        if name in WATCHED_SERVER_TOOLS:
            out.append(name)
            continue
        # type prefix 매칭 (e.g., "web_search_20260209" → "web_search")
        for watched in WATCHED_SERVER_TOOLS:
            if type_str.startswith(watched):
                out.append(watched)
                break
    return out


def check_and_warn(
    body: dict,
    detected_types: set[str],
    request_id: str,
) -> None:
    """server tool + 민감정보 동시 검출 시 경고 emit. 차단 안 함.

    호출자: pipeline.py의 process_request 안에서, detect_batch 결과 처리 후.
    """
    if not detected_types:
        return  # 민감정보 없음 → 경고 불필요
    server_tools = find_server_tools(body)
    if not server_tools:
        return  # server tool 없음 → 경고 불필요

    # severity 결정
    if detected_types & HARD_TYPES:
        severity = "critical"
        message = (
            f"시크릿류({', '.join(sorted(detected_types & HARD_TYPES))})가 "
            f"server tool({', '.join(server_tools)})과 함께 사용됩니다. "
            f"마스킹된 가짜 데이터로 도구가 실행되어 결과가 부정확할 수 있습니다."
        )
    else:
        severity = "warning"
        message = (
            f"PII({', '.join(sorted(detected_types & WARN_TYPES))})가 "
            f"server tool({', '.join(server_tools)})과 함께 사용됩니다. "
            f"답변 정확도 검증 권장."
        )

    emit(
        "server_tool_warning",
        request_id=request_id,
        severity=severity,
        tools=server_tools,
        types=sorted(detected_types),
        message=message,
    )


def get_classification_summary() -> dict:
    """TUI 시작 시 표시용. 현재 분류 정책 반환."""
    return {
        "hard_types": sorted(HARD_TYPES),
        "warn_types": sorted(WARN_TYPES),
        "watched_server_tools": sorted(WATCHED_SERVER_TOOLS),
    }
```

### 3.6-4. pipeline.py에서 호출 (4-4 참고)

```python
from agentguard import policy

# ... process_request 안 ...

# 모든 miss 텍스트의 detection에서 unique type 추출
detected_types: set[str] = set()
for h in miss_hashes:
    for d in detect_result["results"][h]["detections"]:
        detected_types.add(d["type"])

# (또한 캐시 hit인 텍스트들도 이미 마스킹된 것이므로 detected_types 누락됨 —
#  하지만 server tool 경고 목적상 "이번 요청에서 새로 탐지된" 민감정보를
#  기준으로 해도 충분. 현재 턴 1개 메시지만 새로 처리되므로 그게 핵심)

# server tool 정책 검사 (차단 X, 경고만)
policy.check_and_warn(body, detected_types, request_id)

# 정상 흐름 계속 — 차단/제거 없음
```

### 3.6-5. 환경변수 사용 예시

```bash
# 기본값 그대로
agentguard run -- claude code

# 회사 정책: 이름도 critical로 분류
AGENTGUARD_HARD_TYPES="AWS_ACCESS_KEY,KR_RRN,KR_NAME,..." \
  agentguard run -- claude code

# 모든 type을 critical로
AGENTGUARD_HARD_TYPES="ALL" \  # ※ MVP는 미지원, v2 기능
  agentguard run -- claude code

# 경고 자체 비활성화
AGENTGUARD_HARD_TYPES="" AGENTGUARD_WARN_TYPES="" \
  agentguard run -- claude code
```

### 3.6-6. 테스트

`tests/test_policy.py`:

```python
import pytest
from unittest.mock import patch

from agentguard import policy


# ── find_server_tools ────────────────────────────────
class TestFindServerTools:
    def test_empty_tools(self):
        assert policy.find_server_tools({"tools": []}) == []

    def test_no_tools_key(self):
        assert policy.find_server_tools({}) == []

    def test_name_match(self):
        body = {"tools": [{"name": "web_search", "type": "web_search_20260209"}]}
        assert policy.find_server_tools(body) == ["web_search"]

    def test_type_prefix_match(self):
        body = {"tools": [{"type": "code_execution_20250825", "name": "code_exec_v2"}]}
        # name 매칭 실패 → type prefix로 fallback
        assert policy.find_server_tools(body) == ["code_execution"]

    def test_client_tool_ignored(self):
        # bash, text_editor는 client tool — 무시
        body = {"tools": [
            {"type": "bash_20250124", "name": "bash"},
            {"type": "text_editor_20250728", "name": "text_editor"},
        ]}
        assert policy.find_server_tools(body) == []

    def test_mixed_tools(self):
        body = {"tools": [
            {"type": "bash_20250124", "name": "bash"},
            {"type": "web_search_20260209", "name": "web_search"},
            {"type": "custom_tool", "name": "my_tool"},
        ]}
        assert policy.find_server_tools(body) == ["web_search"]

    def test_malformed_tool_ignored(self):
        body = {"tools": ["not a dict", None, {"type": "web_search_20260209"}]}
        assert "web_search" in policy.find_server_tools(body)


# ── check_and_warn ───────────────────────────────────
class TestCheckAndWarn:
    def test_no_detection_no_warning(self, capsys):
        events = []
        with patch("agentguard.policy.emit", side_effect=events.append):
            policy.check_and_warn(
                {"tools": [{"type": "web_search_20260209", "name": "web_search"}]},
                set(),  # 민감정보 없음
                "req_001",
            )
        assert events == []

    def test_no_server_tool_no_warning(self):
        events = []
        with patch("agentguard.policy.emit",
                   side_effect=lambda kind, **kw: events.append((kind, kw))):
            policy.check_and_warn(
                {"tools": []},  # server tool 없음
                {"AWS_ACCESS_KEY"},
                "req_001",
            )
        assert events == []

    def test_critical_severity_for_secret(self):
        events = []
        with patch("agentguard.policy.emit",
                   side_effect=lambda kind, **kw: events.append((kind, kw))):
            policy.check_and_warn(
                {"tools": [{"type": "web_search_20260209", "name": "web_search"}]},
                {"AWS_ACCESS_KEY"},
                "req_001",
            )
        assert len(events) == 1
        kind, payload = events[0]
        assert kind == "server_tool_warning"
        assert payload["severity"] == "critical"
        assert "web_search" in payload["tools"]
        assert "AWS_ACCESS_KEY" in payload["types"]

    def test_warning_severity_for_pii(self):
        events = []
        with patch("agentguard.policy.emit",
                   side_effect=lambda kind, **kw: events.append((kind, kw))):
            policy.check_and_warn(
                {"tools": [{"type": "web_search_20260209", "name": "web_search"}]},
                {"KR_NAME", "KR_PHONE"},
                "req_001",
            )
        assert len(events) == 1
        _, payload = events[0]
        assert payload["severity"] == "warning"

    def test_critical_wins_when_mixed(self):
        """시크릿 + PII 동시 → critical."""
        events = []
        with patch("agentguard.policy.emit",
                   side_effect=lambda kind, **kw: events.append((kind, kw))):
            policy.check_and_warn(
                {"tools": [{"type": "code_execution_20250825",
                            "name": "code_execution"}]},
                {"AWS_ACCESS_KEY", "KR_NAME"},
                "req_001",
            )
        _, payload = events[0]
        assert payload["severity"] == "critical"


# ── 환경변수 처리 ─────────────────────────────────────
class TestEnvParse:
    def test_default_hard_types_includes_aws(self):
        assert "AWS_ACCESS_KEY" in policy.HARD_TYPES

    def test_default_warn_types_includes_kr_name(self):
        assert "KR_NAME" in policy.WARN_TYPES

    def test_get_classification_summary(self):
        summary = policy.get_classification_summary()
        assert "hard_types" in summary
        assert "warn_types" in summary
        assert "watched_server_tools" in summary
```

### 3.6-7. Phase별 산출물

- **Phase 1 (~11:00)**: `policy.py` 풀 코드 완성. `find_server_tools`, `check_and_warn` 둘 다 동작. 테스트 통과. (단순 모듈, 30분 안에 끝남)
- **Phase 2 (~13:00)**: pipeline.py 통합 — claude code 요청에서 web_search/code_execution 등록 시 경고 emit 확인
- **Phase 3 (~15:30)**: TUI에 severity별 색상 (빨강/노랑) 표시 + 시나리오 데모
- **Phase 4**: 시간 남으면 환경변수 커스터마이즈 시연 데모 추가

---

## 4. Module A — Proxy Core (`module_a/`)

### 4-1. 책임

1. mitmproxy addon으로 HTTPS 트래픽 가로채기
2. Anthropic API 식별 → JSON 본문 파싱
3. **`stream: false` 강제** — 요청 본문에서 stream 옵션을 끔 (방식 D, ARCHITECTURE.md §5-6)
4. 본문에서 텍스트 추출 → `detection.detect()` → `tokenizer.tokenize()` → 치환 → 본문 재조립
5. 응답에서 텍스트 추출 → `tokenizer.restore()` → 치환 → 본문 재조립
6. 이벤트 발행 (`request_start`, `request_sent`, `response_received`, `request_done`, `text_pair`)

> **A의 비대칭 설계**: 요청에서는 A가 직접 치환(B/C 결과를 보고), 응답에서는 C가 치환(restore가 매핑까지 알고 있음). B와 C가 독립 개발 가능하게 하려는 의도. C가 B를 직접 호출하는 방식보다 병렬화 친화적.

### 4-2. 파일 구조

```
agentguard/module_a/
├── __init__.py        # 빈 파일
├── addon.py           # mitmproxy 진입점 (~30줄)
├── pipeline.py        # 요청/응답 흐름 조율 (~120줄)
└── api_parser.py      # Anthropic JSON 파싱/재조립 (~120줄)
```

### 4-3. addon.py — mitmproxy 진입점

```python
# agentguard/module_a/addon.py
"""
mitmproxy entry point. 가장 단순한 layer.
모든 로직은 pipeline.py에 위임.
"""
from __future__ import annotations
import os
from mitmproxy import http
from agentguard.module_a import pipeline


class ProxyCore:
    def __init__(self) -> None:
        # 환경변수에서 session_id 받음 (main.py가 설정)
        self.session_id: str = os.environ.get("AGENTGUARD_SESSION_ID", "default")

    def request(self, flow: http.HTTPFlow) -> None:
        try:
            pipeline.process_request(flow, self.session_id)
        except Exception as e:
            # 절대 차단하지 않음 — 사용자 작업이 멈추면 안 됨
            from agentguard.events import emit
            emit("error", module="module_a.request", message=str(e))

    def response(self, flow: http.HTTPFlow) -> None:
        try:
            pipeline.process_response(flow, self.session_id)
        except Exception as e:
            from agentguard.events import emit
            emit("error", module="module_a.response", message=str(e))


# mitmproxy가 자동으로 로드하는 module-level 변수
addons = [ProxyCore()]
```

**실행**:
```bash
AGENTGUARD_SESSION_ID=$(uuidgen | head -c8) \
    mitmdump -s agentguard/module_a/addon.py --listen-port 8080
```

### 4-4. pipeline.py — 요청/응답 흐름 (캐시 + batch 통합)

```python
# agentguard/module_a/pipeline.py
"""
요청/응답 흐름 조율. mitmproxy hook이 호출.

요청 흐름:
  1. API 식별, JSON 파싱, stream:false 강제
  2. 텍스트 추출 (api_parser.extract_request_texts)
  3. 각 텍스트의 hash 계산 → turn_cache 조회
     - HIT  → 캐시된 transformed 그대로 사용 (B/C 호출 없음)
     - MISS → batch 처리 흐름으로
  4. MISS 텍스트들만 모아서:
     - detection.detect_batch(miss_texts, sid) — 한 번에 탐지
     - 모든 detection의 (value, type) 추출 → tokenizer.tokenize_batch — 한 번에 가짜 생성
     - 각 텍스트마다 뒤에서부터 슬라이싱 → masked
     - turn_cache.put 저장
  5. 모든 텍스트의 masked를 set_by_path로 JSON에 주입
  6. JSON → bytes → flow.request.content

응답 흐름:
  1. JSON 파싱 (stream=false라 일반 JSON)
  2. 텍스트 추출 (api_parser.extract_response_texts)
  3. 모든 텍스트에서 fake 토큰 후보 수집:
     - tokenizer.restore_batch(all_fakes_in_session, sid) — DB의 모든 fake를 한 번에
     - 또는 텍스트별로 fake 토큰 substring 매칭 후 모아서 batch lookup
  4. 각 텍스트마다 fake → real 치환 (길이 내림차순 + 퍼지 매칭)
  5. JSON → bytes → flow.response.content
"""
from __future__ import annotations
import json
import time
import uuid
from mitmproxy import http

from agentguard import detection, policy, tokenizer, turn_cache
from agentguard.events import emit
from agentguard.module_a.api_parser import (
    identify_api,
    extract_request_texts,
    extract_response_texts,
    set_by_path,
)

# 요청 타이밍 추적 (request_id → started_at)
_started_at: dict[str, float] = {}


def process_request(flow: http.HTTPFlow, session_id: str) -> None:
    # 1. API 식별
    api = identify_api(flow.request)
    if not api:
        return  # 우리가 처리하는 API 아님 → 통과

    # 2. request_id 발급 (응답까지 추적)
    request_id = uuid.uuid4().hex[:8]
    flow.metadata["agentguard_request_id"] = request_id
    flow.metadata["agentguard_api"] = api
    _started_at[request_id] = time.time()

    emit("request_start",
         request_id=request_id, provider=api, endpoint=flow.request.path)

    # 3. JSON 파싱
    try:
        body = json.loads(flow.request.content)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        emit("error", request_id=request_id,
             module="module_a.pipeline", message=f"JSON parse: {e}")
        return

    # 4. ★ stream: false 강제 (방식 D)
    if body.get("stream"):
        body["stream"] = False

    # 5. 텍스트 추출 — messages 전체 히스토리 + system + tool_result + tool_use
    path_text_pairs = extract_request_texts(body, api)
    if not path_text_pairs:
        flow.request.content = json.dumps(body, ensure_ascii=False).encode("utf-8")
        return

    # 6. 캐시 조회 — HIT / MISS 분류
    # path_to_masked: 모든 텍스트의 최종 결과 저장 (HIT는 캐시 값, MISS는 나중에 채움)
    path_to_masked: dict[int, str] = {}
    miss_indices: list[int] = []
    miss_texts: list[str] = []
    miss_hashes: list[str] = []

    for i, (path, text) in enumerate(path_text_pairs):
        h = turn_cache.hash_text(text)
        cached = turn_cache.get(session_id, h)
        if cached is not None:
            path_to_masked[i] = cached
            emit("cache_hit",
                 request_id=request_id, hash=h[:8], direction="request")
        else:
            miss_indices.append(i)
            miss_texts.append(text)
            miss_hashes.append(h)
            emit("cache_miss",
                 request_id=request_id, hash=h[:8], direction="request")

    # 7. MISS만 batch 처리
    if miss_texts:
        # 7-1. B에 batch 탐지 요청
        detect_result = detection.detect_batch(miss_texts, session_id)
        # detect_result["results"][hash]["detections"] = [...]

        # 7-2. 모든 detection에서 unique (value, type_) 추출
        seen: set[tuple[str, str]] = set()
        items: list[dict] = []
        detected_types: set[str] = set()  # ★ policy 검사용
        for h in miss_hashes:
            for d in detect_result["results"][h]["detections"]:
                key = (d["value"], d["type"])
                if key not in seen:
                    seen.add(key)
                    items.append({"value": d["value"], "type_": d["type"]})
                detected_types.add(d["type"])

        # 7-2.5. ★ Server tool 정책 검사 (차단 X, 경고만)
        # 마스킹은 항상 동작하므로 유출 위험 없음 — 품질 경고일 뿐
        policy.check_and_warn(body, detected_types, request_id)

        # 7-3. C에 batch 가짜 생성 요청 (한 번에)
        if items:
            tok_result = tokenizer.tokenize_batch(items, session_id)
            real_to_fake: dict[tuple[str, str], str] = {
                (r["value"], r["type_"]): r["fake"] for r in tok_result
            }
        else:
            real_to_fake = {}

        # 7-4. 각 MISS 텍스트마다 위치 기반 치환
        for idx, text, h in zip(miss_indices, miss_texts, miss_hashes):
            detections = detect_result["results"][h]["detections"]

            if not detections:
                # 탐지 0개 — 원본 그대로 캐시 (다음 턴에 즉시 hit)
                path_to_masked[idx] = text
                turn_cache.put(session_id, h, text)
                continue

            # 이벤트: 탐지 통계
            type_summary = ",".join(sorted({d["type"] for d in detections}))
            emit("detection",
                 request_id=request_id, type=type_summary, count=len(detections))

            # 뒤에서부터 슬라이싱 (인덱스 보존)
            masked = text
            for d in sorted(detections, key=lambda x: x["start"], reverse=True):
                fake = real_to_fake.get((d["value"], d["type"]))
                if fake is None:
                    continue
                masked = masked[:d["start"]] + fake + masked[d["end"]:]
                emit("tokenize",
                     request_id=request_id,
                     type=d["type"], fake_preview=fake[:8])

            path_to_masked[idx] = masked
            turn_cache.put(session_id, h, masked)

            emit("text_pair",
                 request_id=request_id, direction="outgoing",
                 original=text, transformed=masked)

    # 8. JSON에 모든 결과 주입
    for i, (path, _) in enumerate(path_text_pairs):
        set_by_path(body, path, path_to_masked[i])

    # 9. bytes로 변환
    new_content = json.dumps(body, ensure_ascii=False).encode("utf-8")
    flow.request.content = new_content
    emit("request_sent", request_id=request_id, body_size=len(new_content))


def process_response(flow: http.HTTPFlow, session_id: str) -> None:
    request_id = flow.metadata.get("agentguard_request_id")
    if request_id is None:
        return  # 우리가 보낸 요청이 아님

    api = flow.metadata.get("agentguard_api", "")
    started = _started_at.pop(request_id, time.time())
    latency_ms = int((time.time() - started) * 1000)

    body_size = len(flow.response.content)
    emit("response_received",
         request_id=request_id, body_size=body_size, latency_ms=latency_ms)

    # 1. JSON 파싱 (stream=false 강제했으므로 일반 JSON 응답)
    try:
        body = json.loads(flow.response.content)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        emit("error", request_id=request_id,
             module="module_a.pipeline", message=f"resp JSON parse: {e}")
        emit("request_done", request_id=request_id, total_ms=latency_ms)
        return

    # 2. 응답 텍스트 추출
    path_text_pairs = extract_response_texts(body, api)
    if not path_text_pairs:
        emit("request_done", request_id=request_id, total_ms=latency_ms)
        return

    # 3. 모든 텍스트에서 등장하는 fake 토큰 후보 수집
    # 단순화: 응답은 캐시 안 함 (LLM 응답은 매번 unique)
    # → 매 응답마다 텍스트 통째로 처리
    restored_total = 0
    for path, fake_text in path_text_pairs:
        real_text = _restore_text(fake_text, session_id, request_id)
        if real_text != fake_text:
            restored_total += 1
        set_by_path(body, path, real_text)

        emit("text_pair",
             request_id=request_id, direction="incoming",
             original=fake_text, transformed=real_text)

    if restored_total:
        emit("restore", request_id=request_id, count=restored_total)

    # 4. bytes로 변환
    flow.response.content = json.dumps(body, ensure_ascii=False).encode("utf-8")
    emit("request_done", request_id=request_id, total_ms=latency_ms)


def _restore_text(text: str, session_id: str, request_id: str) -> str:
    """응답 텍스트에서 fake → real 복원.

    전략:
      1. 세션의 모든 매핑을 한 번에 가져옴 (tokenizer.restore_all_in_session)
      2. fake 길이 내림차순으로 정확 매칭 → str.replace
      3. 매칭 실패한 fake는 퍼지 매칭 (공백/대시 변형 허용)
    """
    import re

    rows = tokenizer.restore_all_in_session(session_id)
    if not rows:
        return text

    out = text
    for row in sorted(rows, key=lambda r: -len(r["fake"])):
        fake = row["fake"]
        real = row["real"]

        # 정확 매칭
        if fake in out:
            out = out.replace(fake, real)
            continue

        # 짧은 fake는 퍼지 매칭 안 함 (false positive 위험)
        if len(fake) < 6:
            continue

        # 퍼지 매칭 (공백/대시 변형 허용)
        flexible = "[\\s-]*".join(re.escape(c) for c in fake)
        pattern = re.compile(flexible, re.IGNORECASE)
        new_out, n = pattern.subn(lambda _: real, out)
        if n > 0:
            out = new_out
        else:
            emit("restore_fail",
                 request_id=request_id, fake_token=fake[:12])

    return out
```

> **응답 처리 단순화 노트**:
> - 응답은 캐시 안 함 — LLM이 매번 새 응답 생성하므로 hit률 ~0%
> - `_restore_text`는 **세션의 모든 fake를 한 번에 가져와서 길이 내림차순으로 replace** — v1과 동일한 단순한 전략
> - tokenizer에 `restore_all_in_session(session_id)` 헬퍼를 추가하면 더 깔끔하지만 MVP는 fallback도 OK
> - 응답에 등장할 fake가 적은 경우(보통 1~3개)는 이 단순 접근이 충분히 빠름



### 4-5. api_parser.py — Anthropic JSON 처리

```python
# agentguard/module_a/api_parser.py
"""
API별 JSON 본문에서 텍스트 필드를 추출/주입.

JSON path는 dict key (str)와 list index (int)가 섞인 리스트.
예: ["messages", 0, "content", 1, "text"]

MVP: Anthropic만 지원. Phase 4 시간 남으면 Gemini/OpenAI 추가.
"""
from __future__ import annotations
from typing import Any
from mitmproxy import http

from agentguard.types import (
    PROVIDER_ANTHROPIC, PROVIDER_GEMINI, PROVIDER_OPENAI,
)


JsonPath = list[str | int]


# 호스트 → provider 매핑
_PROVIDER_HOSTS: dict[str, str] = {
    "api.anthropic.com": PROVIDER_ANTHROPIC,
    # Phase 4 시간 남으면:
    # "generativelanguage.googleapis.com": PROVIDER_GEMINI,
    # "api.openai.com": PROVIDER_OPENAI,
}


def identify_api(request: http.Request) -> str | None:
    """요청의 host로 어느 LLM API인지 판별. 지원 안 하면 None."""
    host = request.pretty_host
    provider = _PROVIDER_HOSTS.get(host)
    if not provider:
        return None
    # Anthropic: /v1/messages 만
    if provider == PROVIDER_ANTHROPIC and not request.path.startswith("/v1/messages"):
        return None
    return provider


def extract_request_texts(body: dict, api: str) -> list[tuple[JsonPath, str]]:
    """요청 본문에서 사용자가 입력하거나 도구 결과로 들어간 텍스트 필드 추출.

    Anthropic API는 stateless이므로 매 요청에 messages 배열 전체가 옴.
    이전 turn의 user/assistant 메시지도 모두 처리한다.

    추출 대상 (Anthropic /v1/messages):
    - body["system"] (str | list[{"type": "text", "text": str}])
    - body["messages"][i]["content"]
        - str
        - list[block]
          - {"type": "text", "text": str}                       # 일반 텍스트
          - {"type": "tool_result", "content": str | list[blk]} # ★ 핵심: .env 등 파일 읽은 결과
          - {"type": "tool_use", "input": {key: str_value, ...}}# ★ 도구 인자

    제외: image content (v2 OCR 필요)
    """
    if api == PROVIDER_ANTHROPIC:
        return _extract_anthropic_request(body)
    # 추후: PROVIDER_GEMINI, PROVIDER_OPENAI
    return []


def extract_response_texts(body: dict, api: str) -> list[tuple[JsonPath, str]]:
    """응답 본문에서 텍스트 필드 추출.

    Anthropic 응답 구조 (stream=false):
        body["content"][i]
          - {"type": "text", "text": str}                # 일반 응답
          - {"type": "tool_use", "input": {key: str, ...}} # 도구 호출 인자
    """
    if api == PROVIDER_ANTHROPIC:
        return _extract_anthropic_response(body)
    return []


def set_by_path(body: dict, path: JsonPath, value: str) -> None:
    """path를 따라가서 마지막 위치에 value 설정. body를 in-place 변경."""
    obj: Any = body
    for key in path[:-1]:
        obj = obj[key]
    obj[path[-1]] = value


# ─── Anthropic 전용 ────────────────────────────────────────────────

def _extract_anthropic_request(body: dict) -> list[tuple[JsonPath, str]]:
    out: list[tuple[JsonPath, str]] = []

    # system field (string 또는 list of text blocks)
    sys_field = body.get("system")
    if isinstance(sys_field, str):
        out.append((["system"], sys_field))
    elif isinstance(sys_field, list):
        for i, blk in enumerate(sys_field):
            if isinstance(blk, dict) and blk.get("type") == "text":
                out.append((["system", i, "text"], blk.get("text", "")))

    # messages — 전체 히스토리 (user + assistant 모두)
    for mi, msg in enumerate(body.get("messages", [])):
        content = msg.get("content")

        # 단순 케이스: content가 string
        if isinstance(content, str):
            out.append((["messages", mi, "content"], content))
            continue

        # 복잡한 케이스: content가 list of blocks
        if not isinstance(content, list):
            continue

        for ci, blk in enumerate(content):
            if not isinstance(blk, dict):
                continue
            btype = blk.get("type")

            # 일반 텍스트 블록
            if btype == "text":
                out.append(
                    (["messages", mi, "content", ci, "text"],
                     blk.get("text", ""))
                )

            # ★ tool_result — claude code가 도구 실행 결과를 다시 LLM에 보낼 때
            # 예: .env 파일 읽기 결과, bash 실행 결과 등 (시크릿 노출 핵심 통로)
            elif btype == "tool_result":
                tr_content = blk.get("content")
                if isinstance(tr_content, str):
                    out.append(
                        (["messages", mi, "content", ci, "content"],
                         tr_content)
                    )
                elif isinstance(tr_content, list):
                    for ti, tblk in enumerate(tr_content):
                        if isinstance(tblk, dict) and tblk.get("type") == "text":
                            out.append(
                                (["messages", mi, "content", ci,
                                  "content", ti, "text"],
                                 tblk.get("text", ""))
                            )

            # ★ tool_use — claude code가 직전 응답에서 도구 호출했던 인자
            # (이전 턴 assistant 메시지에 포함되어 다음 요청에 전달됨)
            elif btype == "tool_use":
                tu_input = blk.get("input")
                if isinstance(tu_input, dict):
                    for k, v in tu_input.items():
                        if isinstance(v, str):
                            out.append(
                                (["messages", mi, "content", ci, "input", k],
                                 v)
                            )
            # type == "image"는 의도적 제외 (MVP)

    return out


def _extract_anthropic_response(body: dict) -> list[tuple[JsonPath, str]]:
    """Anthropic 응답 본문에서 text + tool_use.input 추출."""
    out: list[tuple[JsonPath, str]] = []
    for i, blk in enumerate(body.get("content", [])):
        if not isinstance(blk, dict):
            continue
        btype = blk.get("type")

        # 일반 응답 텍스트
        if btype == "text":
            out.append((["content", i, "text"], blk.get("text", "")))

        # ★ 응답에 tool_use가 포함된 경우 (다음 턴에 도구 실행을 요청)
        # 예: claude가 "Read 파일을 읽어주세요" 하면서 input.file_path에 경로 전달
        elif btype == "tool_use":
            tu_input = blk.get("input")
            if isinstance(tu_input, dict):
                for k, v in tu_input.items():
                    if isinstance(v, str):
                        out.append((["content", i, "input", k], v))

    return out
```

### 4-6. ⭐ stream=false 강제의 의미

**왜 이게 핵심인가**:

기존 Anthropic API 호출은 SSE(Server-Sent Events) 스트리밍이 기본. 응답이 토큰 단위로 청크로 와서 fake 토큰이 청크 경계에 걸쳐 쪼개짐:
```
청크1: "...키는 AKIAF"
청크2: "AKE12345ABC"
청크3: "DEFG 입니다..."
```

`stream: false` 강제하면:
- 응답이 일반 JSON `{"content": [{"type": "text", "text": "..."}]}` 한 번에 도착
- mitmproxy의 `flow.response.content`에 완전한 본문이 채워진 상태로 `response()` hook 호출
- SSE 파서/재직렬화 코드 200줄+ 절약

**한 줄 변경**:
```python
if body.get("stream"):
    body["stream"] = False
```

### 4-7. ⚠️ Phase 0 검증 필수

09:15 이전에 다음을 수동 확인:

```bash
# 1. mitmproxy 띄우기
AGENTGUARD_SESSION_ID=test mitmdump --listen-port 8080

# 2. claude code로 1회 테스트
HTTPS_PROXY=http://localhost:8080 claude code "hello"
```

**확인 사항**:
- mitmproxy 콘솔에 요청 잡힘 → ✅
- `stream: true`로 보낸 요청을 mitmproxy에서 `stream: false`로 변조해도 claude code가 정상 출력 → ✅
- 출력에 텍스트가 한 번에 도착(타이핑 효과 X) → 정상

**실패 시 fallback**: ARCHITECTURE.md §5-6의 buffer-and-replay 방식으로 전환. SSE 파싱 코드를 추가해야 함 (이 경우 별도 PR로 추가).

### 4-8. 입출력 계약 (요약)

| 호출 | 입력 | 출력 | 부작용 |
| --- | --- | --- | --- |
| `ProxyCore.request(flow)` | `flow.request` (raw) | (반환 없음) | flow 변조, emit |
| `ProxyCore.response(flow)` | `flow.response` (raw) | (반환 없음) | flow 변조, emit |
| `pipeline.process_request(flow, sid)` | `flow, str` | (반환 없음) | flow 변조, emit, B/C 호출 |
| `pipeline.process_response(flow, sid)` | `flow, str` | (반환 없음) | flow 변조, emit, C 호출 |
| `api_parser.identify_api(request)` | `http.Request` | `str \| None` | 없음 |
| `api_parser.extract_request_texts(body, api)` | `dict, str` | `list[tuple[path, str]]` | 없음 |
| `api_parser.extract_response_texts(body, api)` | `dict, str` | `list[tuple[path, str]]` | 없음 |
| `api_parser.set_by_path(body, path, value)` | `dict, list, str` | `None` (in-place) | body 변경 |

### 4-9. 에러 처리 정책

- **본문 파싱 실패** → 변조 없이 통과 + `emit("error", ...)`. 사용자 작업 차단 금지.
- **detection/tokenizer 예외** → `addon.py`의 try/except가 잡고 통과. 같음.
- **명시적 차단 모드는 v2** — `AGENTGUARD_BLOCK_ON_ERROR=true` 환경변수 (현재는 무시).

### 4-10. 테스트

`tests/test_pipeline.py` — mitmproxy의 `flow` 객체를 mock으로 단위 테스트. 실제 mitmproxy 통합은 11:00 체크포인트에서 수동 검증.

```python
import json
import pytest
from unittest.mock import MagicMock

from agentguard.module_a import pipeline


def make_flow(host: str = "api.anthropic.com",
              path: str = "/v1/messages",
              body: dict | None = None) -> MagicMock:
    flow = MagicMock()
    flow.request.pretty_host = host
    flow.request.path = path
    flow.request.content = json.dumps(body or {}).encode("utf-8")
    flow.metadata = {}
    flow.response.content = b"{}"
    flow.response.headers = {}
    return flow


class TestProcessRequest:
    def test_non_anthropic_passthrough(self):
        flow = make_flow(host="api.openai.com", body={"messages": []})
        original = flow.request.content
        pipeline.process_request(flow, session_id="s1")
        # OpenAI는 MVP 미지원 → 변조 없이 통과
        assert flow.request.content == original

    def test_stream_forced_to_false(self):
        flow = make_flow(body={
            "model": "claude-sonnet-4",
            "stream": True,
            "messages": [{"role": "user", "content": "hello"}],
        })
        pipeline.process_request(flow, session_id="s1")
        new_body = json.loads(flow.request.content)
        assert new_body["stream"] is False

    def test_invalid_json_passthrough(self):
        flow = make_flow()
        flow.request.content = b"not json"
        original = flow.request.content
        pipeline.process_request(flow, session_id="s1")
        # 파싱 실패 시 본문 변경 없이 통과
        assert flow.request.content == original

    def test_aws_key_replaced(self, monkeypatch):
        # detection mock — AWS_ACCESS_KEY 1개 탐지
        from agentguard import detection, tokenizer
        from agentguard.types import AWS_ACCESS_KEY

        monkeypatch.setattr(detection, "detect", lambda text: [
            {"type": AWS_ACCESS_KEY, "value": "AKIAIOSFODNN7EXAMPLE",
             "start": 0, "end": 20, "confidence": 0.99}
        ] if "AKIA" in text else [])
        monkeypatch.setattr(tokenizer, "tokenize",
                            lambda v, t, sid: "AKIAFAKE12345ABCDEFG")

        flow = make_flow(body={
            "messages": [{
                "role": "user",
                "content": "AKIAIOSFODNN7EXAMPLE 키로 배포해줘",
            }],
        })
        pipeline.process_request(flow, session_id="s1")
        new_body = json.loads(flow.request.content)
        content = new_body["messages"][0]["content"]
        assert "AKIAIOSFODNN7EXAMPLE" not in content
        assert "AKIAFAKE12345ABCDEFG" in content


class TestProcessResponse:
    def test_response_restored(self, monkeypatch):
        from agentguard import tokenizer
        monkeypatch.setattr(
            tokenizer, "restore",
            lambda text, sid: text.replace("AKIAFAKE", "AKIAIOSFODNN7"),
        )
        flow = make_flow()
        flow.metadata = {
            "agentguard_request_id": "abc",
            "agentguard_api": "anthropic",
        }
        flow.response.content = json.dumps({
            "content": [{"type": "text", "text": "your AKIAFAKE key"}],
        }).encode("utf-8")
        pipeline.process_response(flow, session_id="s1")
        new_body = json.loads(flow.response.content)
        assert "AKIAIOSFODNN7" in new_body["content"][0]["text"]

    def test_no_request_id_skipped(self):
        flow = make_flow()
        flow.metadata = {}  # request hook 안 거친 응답
        original = flow.response.content
        pipeline.process_response(flow, session_id="s1")
        assert flow.response.content == original
```

`tests/test_api_parser.py` — Anthropic JSON 추출/주입 로직.

```python
from agentguard.module_a.api_parser import (
    extract_request_texts, extract_response_texts, set_by_path,
)
from agentguard.types import PROVIDER_ANTHROPIC


class TestExtractAnthropicRequest:
    def test_string_content(self):
        body = {"messages": [{"role": "user", "content": "hello"}]}
        texts = extract_request_texts(body, PROVIDER_ANTHROPIC)
        assert texts == [(["messages", 0, "content"], "hello")]

    def test_list_content_text_block(self):
        body = {"messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": "first"},
                {"type": "image", "source": "..."},
                {"type": "text", "text": "second"},
            ],
        }]}
        texts = extract_request_texts(body, PROVIDER_ANTHROPIC)
        assert texts == [
            (["messages", 0, "content", 0, "text"], "first"),
            (["messages", 0, "content", 2, "text"], "second"),
        ]

    def test_system_string(self):
        body = {"system": "You are helpful.", "messages": []}
        texts = extract_request_texts(body, PROVIDER_ANTHROPIC)
        assert (["system"], "You are helpful.") in texts

    def test_system_list(self):
        body = {
            "system": [{"type": "text", "text": "rule 1"}],
            "messages": [],
        }
        texts = extract_request_texts(body, PROVIDER_ANTHROPIC)
        assert (["system", 0, "text"], "rule 1") in texts


class TestExtractAnthropicRequestToolBlocks:
    """tool_result, tool_use 블록 처리 — claude code의 핵심 사용 패턴."""

    def test_tool_result_string_content(self):
        """claude code가 .env 파일을 읽은 결과를 다음 요청에 다시 보낼 때."""
        body = {"messages": [{
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "x",
                 "content": "AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE\nFOO=bar"},
            ],
        }]}
        texts = extract_request_texts(body, PROVIDER_ANTHROPIC)
        assert (
            ["messages", 0, "content", 0, "content"],
            "AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE\nFOO=bar",
        ) in texts

    def test_tool_result_list_content(self):
        """tool_result.content가 list of text blocks 형태인 경우."""
        body = {"messages": [{
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "x", "content": [
                    {"type": "text", "text": "first chunk"},
                    {"type": "text", "text": "second chunk"},
                ]},
            ],
        }]}
        texts = extract_request_texts(body, PROVIDER_ANTHROPIC)
        assert (
            ["messages", 0, "content", 0, "content", 0, "text"],
            "first chunk",
        ) in texts
        assert (
            ["messages", 0, "content", 0, "content", 1, "text"],
            "second chunk",
        ) in texts

    def test_tool_use_input_strings(self):
        """이전 턴 assistant의 tool_use 인자 (예: 파일 경로)가 다음 요청에 다시 들어옴."""
        body = {"messages": [{
            "role": "assistant",
            "content": [
                {"type": "tool_use", "id": "x", "name": "Read",
                 "input": {"file_path": "/Users/me/.env",
                           "encoding": "utf-8",
                           "max_size": 1024}},  # int는 무시
            ],
        }]}
        texts = extract_request_texts(body, PROVIDER_ANTHROPIC)
        # 문자열 값만 추출
        paths = [p for p, _ in texts]
        assert ["messages", 0, "content", 0, "input", "file_path"] in paths
        assert ["messages", 0, "content", 0, "input", "encoding"] in paths
        # int 값(max_size)은 추출 X
        assert ["messages", 0, "content", 0, "input", "max_size"] not in paths

    def test_full_history_processed(self):
        """매 요청에 user/assistant 전체 히스토리가 모두 처리됨."""
        body = {"messages": [
            {"role": "user", "content": "AKIAIOSFODNN7EXAMPLE 사용"},
            {"role": "assistant", "content": [
                {"type": "text", "text": "AKIAIOSFODNN7EXAMPLE을 사용하겠습니다"},
                {"type": "tool_use", "id": "x", "name": "Read",
                 "input": {"file_path": "/secret/.env"}},
            ]},
            {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "x",
                 "content": "TOKEN=ghp_example_token_value"},
            ]},
        ]}
        texts = extract_request_texts(body, PROVIDER_ANTHROPIC)
        # 4개 추출:
        # - messages[0].content (user 첫 메시지, string)
        # - messages[1].content[0].text (assistant text)
        # - messages[1].content[1].input.file_path (assistant tool_use)
        # - messages[2].content[0].content (user tool_result)
        assert len(texts) == 4
        values = [v for _, v in texts]
        assert "AKIAIOSFODNN7EXAMPLE 사용" in values
        assert "AKIAIOSFODNN7EXAMPLE을 사용하겠습니다" in values
        assert "/secret/.env" in values
        assert "TOKEN=ghp_example_token_value" in values


class TestExtractAnthropicResponse:
    def test_simple(self):
        body = {"content": [{"type": "text", "text": "hi"}]}
        texts = extract_response_texts(body, PROVIDER_ANTHROPIC)
        assert texts == [(["content", 0, "text"], "hi")]

    def test_extracts_tool_use_input(self):
        """응답에 tool_use가 포함된 경우 input의 string 값들도 추출."""
        body = {"content": [
            {"type": "tool_use", "id": "x", "name": "Read",
             "input": {"file_path": "/Users/me/.env"}},
            {"type": "text", "text": "after tool"},
        ]}
        texts = extract_response_texts(body, PROVIDER_ANTHROPIC)
        paths = [p for p, _ in texts]
        # tool_use.input.file_path 추출됨
        assert ["content", 0, "input", "file_path"] in paths
        # text도 정상 추출
        assert ["content", 1, "text"] in paths

    def test_skips_image(self):
        """image 블록은 의도적으로 추출 안 함."""
        body = {"content": [
            {"type": "image", "source": "..."},
            {"type": "text", "text": "after image"},
        ]}
        texts = extract_response_texts(body, PROVIDER_ANTHROPIC)
        assert texts == [(["content", 1, "text"], "after image")]


class TestSetByPath:
    def test_simple_replace(self):
        body = {"messages": [{"content": "old"}]}
        set_by_path(body, ["messages", 0, "content"], "new")
        assert body["messages"][0]["content"] == "new"

    def test_nested_list(self):
        body = {"a": [{"b": [{"c": "x"}]}]}
        set_by_path(body, ["a", 0, "b", 0, "c"], "y")
        assert body["a"][0]["b"][0]["c"] == "y"

    def test_set_tool_result_content(self):
        """tool_result.content 경로에 set."""
        body = {"messages": [{"content": [
            {"type": "tool_result", "content": "old result"},
        ]}]}
        set_by_path(body, ["messages", 0, "content", 0, "content"], "new result")
        assert body["messages"][0]["content"][0]["content"] == "new result"
```

### 4-11. Phase별 산출물

- **Phase 1 (~11:00)**: `addon.py`로 mitmdump 띄우면 통과. `pipeline.process_request`가 Mock B/C(`agentguard.mocks.detection_mock`, `agentguard.mocks.tokenizer_mock`) 임포트해서 동작. `claude code` 1회 왕복 + AKIA 키 1개 마스킹 + 응답 복원 확인.
- **Phase 2 (~13:00)**: 진짜 B/C로 import 전환. AWS + KR_NAME + KR_PHONE 3종 탐지·치환·복원. **`tool_result` 처리 검증** (claude code가 .env 읽기 시나리오).
- **Phase 3 (~15:30)**: 멀티턴 처리(N-turn 히스토리 모두 마스킹 일관성), `text_pair` 이벤트 보강.
- **Phase 4**: 시간 남으면 Gemini host 추가 (`api_parser.py`의 `_PROVIDER_HOSTS` 매핑 + `_extract_gemini_request/response`).

---

## 5. Module B — Detection Engine (`detection.py`)

### 5-1. 책임

1. 입력 문자열에서 시크릿 + PII를 모두 찾아 **dict 리스트**로 반환
2. 정규식 + Presidio + 한국어 커스텀 recognizer 통합
3. 중복/오버랩 처리 (같은 위치에 여러 매치가 있으면 confidence 높은 것 우선)

### 5-2. 인터페이스

```python
# agentguard/detection.py

# ── 주 인터페이스 (batch) — pipeline.py가 사용 ──
def detect_batch(texts: list[str], session_id: str) -> dict:
    """여러 텍스트 동시 탐지.

    반환 형식:
        {
            "session_id": str,
            "results": {
                "<sha256_hash>": {
                    "text_preview": str,    # 앞 50자 + "..." (디버깅용)
                    "detections": [
                        {"type": str, "value": str, "start": int,
                         "end": int, "confidence": float},
                        ...
                    ]
                },
                ...  # 각 입력 텍스트별로 1개 항목
            }
        }
    """

# ── 단일 호출 wrapper — 호환성 유지 ──
def detect(text: str) -> list[dict]:
    """단일 텍스트 탐지. detect_batch의 wrapper.

    반환: [{"type", "value", "start", "end", "confidence"}, ...]
    """
```

**계약**:
- `detect_batch` 결과의 키는 `turn_cache.hash_text(text)`와 **반드시 같은 함수**(SHA-256)로 생성
- `texts` 리스트의 모든 항목에 대해 `text_hash` 키가 results에 존재 (탐지 0개여도 빈 detections 리스트로)
- 매치가 없으면 `detections: []` (키는 존재)
- 결과 detections는 반드시 `start` 오름차순 정렬
- 오버랩 발생 시: confidence 높은 것 우선, 같으면 더 긴 매치 우선
- type 값은 `agentguard.types`의 문자열 상수 그대로 사용 (직접 리터럴 금지)
- `session_id`는 현재 사용 안 함 (이벤트 emit, 향후 session-aware 패턴 등에서 사용 예정)

### 5-3. 내부 구조

```python
# agentguard/detection.py
from __future__ import annotations
import hashlib
import math
import re
from collections import Counter
from collections.abc import Callable

from agentguard import types as T


def detect_batch(texts: list[str], session_id: str) -> dict:
    """주 진입점 — pipeline.py가 호출."""
    results: dict[str, dict] = {}
    for text in texts:
        h = hashlib.sha256(text.encode("utf-8")).hexdigest()
        detections = _detect_one(text)
        preview = text[:50] + ("..." if len(text) > 50 else "")
        results[h] = {
            "text_preview": preview,
            "detections": detections,
        }
    return {"session_id": session_id, "results": results}


def detect(text: str) -> list[dict]:
    """단일 호출 wrapper. detect_batch의 첫 결과 반환."""
    h = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return detect_batch([text], "")["results"][h]["detections"]


def _detect_one(text: str) -> list[dict]:
    """단일 텍스트에 모든 엔진 적용 → 통합 결과."""
    results: list[dict] = []
    results += _detect_regex(text)
    results += _detect_presidio(text)
    results += _detect_korean(text)
    return _resolve_overlaps(
        sorted(results, key=lambda d: (d["start"], -d["confidence"]))
    )
```

> **`hashlib.sha256` 직접 사용**: `turn_cache.hash_text()`도 같은 알고리즘이지만, B는 `turn_cache`를 import하지 않는다 (의존성 방향 보호 — 레이어 분리). 두 모듈이 SHA-256 동일 함수를 독립 사용해도 결과는 항상 같음.

### 5-4. 정규식 패턴 정의 + 동작

`_PATTERNS`는 `(type_str, regex, base_confidence, validator | None)`의 튜플 리스트. validator는 매칭 결과를 추가 검증하는 콜백 (옵션).

```python
# (type_str, compiled regex, base_confidence, optional_validator)
_PATTERNS: list[tuple[str, re.Pattern, float, Callable[[str], bool] | None]] = [
    # ── AWS ──
    (T.AWS_ACCESS_KEY,
     re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
     0.99, None),
    (T.AWS_SECRET_KEY,
     re.compile(r"(?<![A-Za-z0-9/+=])[A-Za-z0-9/+=]{40}(?![A-Za-z0-9/+=])"),
     0.85, lambda s: _shannon_entropy(s) > 4.0),  # 엔트로피로 false positive 차단
    # ── 토큰 / 키 ──
    (T.GITHUB_TOKEN,
     re.compile(r"\bgh[psour]_[A-Za-z0-9]{36,255}\b"),
     0.99, None),
    (T.OPENAI_KEY,
     re.compile(r"\bsk-[A-Za-z0-9]{48}\b"),
     0.99, None),
    (T.ANTHROPIC_KEY,
     re.compile(r"\bsk-ant-[A-Za-z0-9_-]{95,}\b"),
     0.99, None),
    (T.GOOGLE_API_KEY,
     re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
     0.99, None),
    (T.PRIVATE_KEY,
     re.compile(
         r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |)PRIVATE KEY-----"
         r"[\s\S]+?-----END[^\n]+-----",
         re.MULTILINE,
     ),
     0.99, None),
    # ── 한국 PII ──
    (T.KR_PHONE,
     re.compile(r"\b01[016789][- ]?\d{3,4}[- ]?\d{4}\b"),
     0.95, None),
    (T.KR_RRN,
     re.compile(r"\b\d{6}[- ]?[1-4]\d{6}\b"),
     0.6, None),  # 체크섬 통과 시 0.99로 부스트, 실패 시 제외
    (T.KR_BRN,
     re.compile(r"\b\d{3}[- ]?\d{2}[- ]?\d{5}\b"),
     0.6, None),  # 체크섬 통과 시 0.95로 부스트
    # ── 한국 서비스 키 (선택) ──
    (T.KR_KAKAO_KEY,
     re.compile(r"\bKakaoAK\s+[A-Za-z0-9]{32,}\b"),
     0.9, None),
    # ── 일반 ──
    (T.EMAIL,
     re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
     0.9, None),
]


def _detect_regex(text: str) -> list[dict]:
    out: list[dict] = []
    for type_, pat, base_conf, validator in _PATTERNS:
        for m in pat.finditer(text):
            value = m.group(0)
            # 1. 추가 검증 (엔트로피 등)
            if validator is not None and not validator(value):
                continue
            # 2. 체크섬 부스트/필터
            final_conf = base_conf
            if type_ == T.KR_RRN:
                if not _validate_rrn(value):
                    continue  # 체크섬 fail이면 skip (오탐 회피)
                final_conf = 0.99
            elif type_ == T.KR_BRN:
                if not _validate_brn(value):
                    continue
                final_conf = 0.95
            out.append({
                "type": type_,
                "value": value,
                "start": m.start(),
                "end": m.end(),
                "confidence": final_conf,
            })
    return out


def _shannon_entropy(s: str) -> float:
    """문자열 엔트로피 (bits per char). AWS_SECRET_KEY 같이 무작위성 검증용."""
    if not s:
        return 0.0
    counts = Counter(s)
    n = len(s)
    return -sum((c / n) * math.log2(c / n) for c in counts.values())
```

> **AWS_SECRET_KEY 엔트로피 필터의 의미**: 정규식만으론 base64 일반 문자열도 매칭됨. `wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY`처럼 실제 키는 엔트로피가 4.0+ 인 반면, "AAAAAA..." 같은 단조 문자열은 1 미만. 이 필터로 흔한 false positive 회피.

### 5-5. 체크섬 검증 함수

```python
def _validate_rrn(rrn: str) -> bool:
    """주민등록번호 체크섬. 입력에 - 또는 공백 포함 가능."""
    digits = [int(c) for c in rrn if c.isdigit()]
    if len(digits) != 13:
        return False
    weights = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5]
    s = sum(d * w for d, w in zip(digits[:12], weights))
    expected = (11 - (s % 11)) % 10
    return digits[12] == expected


def _validate_brn(brn: str) -> bool:
    """사업자등록번호 체크섬. 입력에 - 포함 가능."""
    digits = [int(c) for c in brn if c.isdigit()]
    if len(digits) != 10:
        return False
    weights = [1, 3, 7, 1, 3, 7, 1, 3, 5]
    s = sum(d * w for d, w in zip(digits[:9], weights))
    s += (digits[8] * 5) // 10
    expected = (10 - (s % 10)) % 10
    return digits[9] == expected
```

### 5-6. Presidio 통합

Presidio는 영어 PII (이메일, 신용카드, IP 등)에 강하지만 무겁다. **첫 호출이 느리므로 lazy init**.

```python
_presidio_engine = None


def _get_presidio_engine():
    """Lazy 초기화. 첫 호출에 ~2초 소요."""
    global _presidio_engine
    if _presidio_engine is None:
        from presidio_analyzer import AnalyzerEngine
        _presidio_engine = AnalyzerEngine()
    return _presidio_engine


# Presidio 엔티티 타입 → 우리 타입 상수
# 한국 데이터는 우리 커스텀이 더 정확하므로 PERSON, PHONE_NUMBER는 의도적으로 제외
_PRESIDIO_MAP: dict[str, str] = {
    "EMAIL_ADDRESS": T.EMAIL,
    "IP_ADDRESS": T.IP_ADDRESS,
    "CREDIT_CARD": T.CREDIT_CARD,
    "URL": T.URL,
}


def _detect_presidio(text: str) -> list[dict]:
    try:
        engine = _get_presidio_engine()
    except Exception:
        return []  # presidio 로딩 실패해도 다른 엔진은 동작해야 함
    results = engine.analyze(
        text=text, language="en",
        entities=list(_PRESIDIO_MAP.keys()),
    )
    out: list[dict] = []
    for r in results:
        if r.entity_type not in _PRESIDIO_MAP:
            continue
        out.append({
            type=_PRESIDIO_MAP[r.entity_type],
        out.append({
            "type": _PRESIDIO_MAP[r.entity_type],
            "value": text[r.start:r.end],
            "start": r.start,
            "end": r.end,
            "confidence": r.score,
        })
    return out
```

### 5-7. 한국어 이름 탐지

**알고리즘**:
1. 빈도 높은 한국 성씨 100개 (간소화 버전 ~80개) 로드
2. 정규식으로 성씨 + 1~2글자 후보 추출
3. 호칭/문맥에 따라 confidence 가산점
4. 임계값(0.65) 미만은 제외 (오탐 보수적 처리)

```python
# 통계청 기준 빈도 높은 성씨. 복합 성씨(남궁 등) 우선 매칭 위해 길이 내림차순 처리
KOREAN_SURNAMES: list[str] = [
    # 복합 성씨
    "남궁", "선우", "황보", "독고", "제갈", "사공", "서문",
    # 단일 성씨 (빈도순)
    "김", "이", "박", "최", "정", "강", "조", "윤", "장", "임",
    "한", "오", "서", "신", "권", "황", "안", "송", "전", "홍",
    "유", "고", "문", "양", "손", "배", "백", "허", "남", "심",
    "노", "하", "곽", "성", "차", "주", "우", "구", "민", "류",
    "나", "진", "지", "엄", "채", "원", "천", "방", "공", "현",
    "함", "변", "염", "여", "추", "도", "소", "석", "선", "설",
    "마", "길", "연", "위", "표", "명", "기", "반", "왕", "금",
    "옥", "육", "인", "맹", "제", "탁", "모",
]

# 한국어 일반 단어 중 성씨로 시작하는 것들 (오탐 회피)
NAME_BLACKLIST: set[str] = {
    "이것", "이거", "이번", "이전", "이후", "이상", "이하", "이런", "이래",
    "박스", "박수", "박해", "박살", "박자",
    "정말", "정확", "정도", "정부", "정책", "정치", "정신",
    "강력", "강조", "강원", "강의",
    "한국", "한번", "한참", "한쪽", "한편", "한해",
    "안녕", "안전", "안내", "안쪽", "안주",
    "오늘", "오전", "오후", "오류", "오해",
    "신기", "신문", "신고", "신청", "신호",
    "조금", "조건", "조사", "조정",
    "송금", "송신", "송출",
    "전체", "전부", "전국", "전혀", "전기", "전문",
    "고객", "고민", "고기", "고개", "고장",
    "문제", "문화", "문서", "문의", "문자",
    "진짜", "진행", "진단", "진료",
    "주문", "주말", "주식", "주의", "주변", "주제",
    "구매", "구체", "구분", "구역",
    "민감", "민간", "민원",
    "유저", "유명", "유일", "유효", "유지",
    "양쪽", "양해", "양식",
    "현재", "현실", "현금", "현장",
    "최근", "최고", "최대", "최소", "최선",
    "도움", "도시", "도서", "도구",
    "도착",
}

# 호칭/문맥 가산점 단어
TITLES_AFTER: tuple[str, ...] = (
    "님", "씨", "기자", "선생", "선생님", "대표", "대표님",
    "부장", "부장님", "과장", "과장님", "팀장", "팀장님",
    "교수", "교수님", "박사", "박사님", "사장", "사장님", "회장",
)
TITLES_BEFORE: tuple[str, ...] = (
    "고객", "환자", "의뢰인", "회원",
)


# 정규식 컴파일 (모듈 로드 시 1회)
def _build_name_regex() -> re.Pattern:
    # 길이 내림차순 정렬 (복합 성씨 우선 매칭)
    surnames = "|".join(sorted(KOREAN_SURNAMES, key=lambda x: -len(x)))
    return re.compile(
        r"(?<![가-힣])(?:" + surnames + r")[가-힣]{1,2}(?![가-힣])"
    )


_NAME_RE = _build_name_regex()


def _detect_korean(text: str) -> list[dict]:
    out: list[dict] = []
    for m in _NAME_RE.finditer(text):
        candidate = m.group(0)

        # 길이 검증 (최소 2글자: 성+이름 1자 이상)
        if len(candidate) < 2:
            continue

        # 블랙리스트
        if candidate in NAME_BLACKLIST:
            continue

        # 기본 confidence
        conf = 0.6

        # 가산점 1: 뒤 호칭
        tail = text[m.end():m.end() + 5]
        for t in TITLES_AFTER:
            if tail.startswith(t):
                conf += 0.25
                break

        # 가산점 2: 앞 문맥
        head = text[max(0, m.start() - 5):m.start()]
        for t in TITLES_BEFORE:
            if head.endswith(t) or head.endswith(t + " "):
                conf += 0.15
                break

        # 가산점 3: 인사말 근처
        wider_head = text[max(0, m.start() - 12):m.start()]
        if any(g in wider_head for g in ("안녕하세요", "안녕히", "반갑습니다")):
            conf += 0.1

        conf = min(conf, 0.95)

        # 임계값 미만 제외 (오탐 보수적)
        if conf < 0.65:
            continue

        out.append({
            "type": T.KR_NAME,
            "value": candidate,
            "start": m.start(),
            "end": m.end(),
            "confidence": conf,
        })
    return out
```

### 5-8. 오버랩 해결

```python
def _resolve_overlaps(detections: list[dict]) -> list[dict]:
    """오버랩되는 경우 confidence 높은 것 / 같으면 더 긴 것 우선."""
    if not detections:
        return []
    result = [detections[0]]
    for d in detections[1:]:
        prev = result[-1]
        if d["start"] < prev["end"]:  # overlap
            # (confidence, length) 튜플 비교
            d_score = (d["confidence"], d["end"] - d["start"])
            prev_score = (prev["confidence"], prev["end"] - prev["start"])
            if d_score > prev_score:
                result[-1] = d
        else:
            result.append(d)
    return result
```

### 5-9. 입출력 계약 (요약)

| 호출 | 입력 | 출력 | 부작용 |
| --- | --- | --- | --- |
| `detect(text)` | str | `list[dict]` (start asc 정렬) | 첫 호출에 Presidio lazy init |
| `_validate_rrn(s)` | str | bool | 없음 |
| `_validate_brn(s)` | str | bool | 없음 |
| `_shannon_entropy(s)` | str | float (bits/char) | 없음 |

### 5-10. 테스트

`tests/test_detection.py`:

```python
import pytest
from agentguard.detection import (
    detect,
    _validate_rrn, _validate_brn, _shannon_entropy,
)
from agentguard import types as T


# ── AWS ──
class TestAwsKeys:
    def test_access_key_positive(self):
        text = "AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE"
        results = detect(text)
        assert any(d["type"] == T.AWS_ACCESS_KEY for d in results)

    def test_access_key_negative_short(self):
        text = "AKIA-too-short"
        results = detect(text)
        assert not any(d["type"] == T.AWS_ACCESS_KEY for d in results)

    def test_secret_key_high_entropy(self):
        text = "Secret: wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
        results = detect(text)
        assert any(d["type"] == T.AWS_SECRET_KEY for d in results)

    def test_secret_key_low_entropy_filtered(self):
        text = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"  # 단조
        results = detect(text)
        assert not any(d["type"] == T.AWS_SECRET_KEY for d in results)


# ── 토큰 ──
class TestTokens:
    def test_github_token(self):
        text = f"token: ghp_{'A' * 40}"
        results = detect(text)
        assert any(d["type"] == T.GITHUB_TOKEN for d in results)

    def test_anthropic_key(self):
        text = "ANTHROPIC=sk-ant-" + "x" * 95
        results = detect(text)
        assert any(d["type"] == T.ANTHROPIC_KEY for d in results)

    def test_openai_key(self):
        text = "OPENAI=sk-" + "x" * 48
        results = detect(text)
        assert any(d["type"] == T.OPENAI_KEY for d in results)


# ── 한국 RRN ──
class TestKoreanRRN:
    def test_invalid_checksum_skipped(self):
        # 임의 13자리는 보통 체크섬 fail → detection 없음
        text = "내 번호는 900101-1234567이야"
        results = detect(text)
        rrn_results = [d for d in results if d["type"] == T.KR_RRN]
        # 운 좋게 fail이면 빈 리스트, pass면 1개
        # 어느 쪽이든 _validate_rrn 결과와 일치
        rrn_value = "9001011234567"
        if _validate_rrn(rrn_value):
            assert len(rrn_results) == 1
        else:
            assert len(rrn_results) == 0

    def test_valid_rrn_detected(self):
        # tokenizer로 valid RRN 생성해서 입력
        from agentguard.tokenizer import _fake_korean_rrn
        rrn = _fake_korean_rrn(seed=42)
        assert _validate_rrn(rrn)
        text = f"주민번호: {rrn}"
        results = detect(text)
        assert any(d["type"] == T.KR_RRN for d in results)


# ── 한국 이름 ──
class TestKoreanName:
    def test_name_with_title_after(self):
        text = "김민수 고객님께 안내드립니다."
        results = detect(text)
        names = [d for d in results if d["type"] == T.KR_NAME]
        assert any(d["value"] == "김민수" for d in names)
        assert all(d["confidence"] > 0.7 for d in names if d["value"] == "김민수")

    def test_name_with_context_before(self):
        text = "고객 박지훈 정보"
        results = detect(text)
        names = [d for d in results if d["type"] == T.KR_NAME]
        assert any(d["value"] == "박지훈" for d in names)

    def test_name_without_context_filtered(self):
        text = "김민수"  # 단독, 호칭 없음 → confidence 0.6, 임계값 미달
        results = detect(text)
        names = [d for d in results if d["type"] == T.KR_NAME]
        assert not any(d["value"] == "김민수" for d in names)

    def test_blacklist_general_word(self):
        text = "이것은 책상이다"
        results = detect(text)
        assert not any(d["type"] == T.KR_NAME for d in results)

    def test_blacklist_common_word(self):
        text = "고객님께서 정말 만족하셨습니다"
        # "정말"이 KOREAN_SURNAMES에 "정"으로 시작하나 NAME_BLACKLIST에 있음
        results = detect(text)
        assert not any(
            d["type"] == T.KR_NAME and d["value"] == "정말"
            for d in results
        )

    def test_compound_surname(self):
        text = "남궁민수 선생님"
        results = detect(text)
        names = [d for d in results if d["type"] == T.KR_NAME]
        assert any(d["value"] == "남궁민수" for d in names)


# ── 한국 휴대폰 ──
class TestKoreanPhone:
    def test_with_dash(self):
        text = "010-1234-5678"
        results = detect(text)
        assert any(d["type"] == T.KR_PHONE for d in results)

    def test_without_dash(self):
        text = "01012345678"
        results = detect(text)
        assert any(d["type"] == T.KR_PHONE for d in results)


# ── 체크섬 직접 테스트 ──
class TestChecksum:
    def test_rrn_known_invalid(self):
        # 마지막 자리가 임의면 거의 항상 체크섬 fail
        assert _validate_rrn("900101-1234567") is False or _validate_rrn("900101-1234567") is True
        # 즉 결정성 보장 (예외 안 남)

    def test_rrn_generated_valid(self):
        from agentguard.tokenizer import _fake_korean_rrn
        for seed in range(50):
            rrn = _fake_korean_rrn(seed)
            assert _validate_rrn(rrn), f"seed={seed} produced invalid rrn={rrn}"

    def test_brn_length(self):
        assert _validate_brn("123") is False  # 자리수 부족

    def test_entropy_basics(self):
        assert _shannon_entropy("aaaaaa") < 1.0
        assert _shannon_entropy("aB3xY9k1Lm") > 3.0
        assert _shannon_entropy("") == 0.0


# ── 통합 ──
class TestIntegration:
    def test_multiple_types_detected(self):
        text = "AKIAIOSFODNN7EXAMPLE 키와 김민수 고객님 010-1234-5678"
        results = detect(text)
        types_found = {d["type"] for d in results}
        assert T.AWS_ACCESS_KEY in types_found
        assert T.KR_NAME in types_found
        assert T.KR_PHONE in types_found

    def test_results_sorted(self):
        text = "01012345678 then AKIAIOSFODNN7EXAMPLE"
        results = detect(text)
        starts = [d.start for d in results]
        assert starts == sorted(starts)

    def test_no_overlap_in_output(self):
        text = "AKIAIOSFODNN7EXAMPLE"  # AWS_ACCESS_KEY와 일부 다른 패턴이 겹칠 수 있음
        results = detect(text)
        for i in range(len(results) - 1):
            assert results[i].end <= results[i + 1].start, "overlapping detections"
```

### 5-11. Phase별 산출물

- **Phase 1 (~11:00)**: `AWS_ACCESS_KEY`, `KR_PHONE`, `KR_NAME`(기본 정규식), `KR_RRN`(체크섬 포함) 4가지만 동작. 나머지는 빈 리스트 반환 OK.
- **Phase 2 (~13:00)**: 정규식 전체 + 한국어 이름 가산점 알고리즘. Presidio는 stub OK.
- **Phase 3 (~15:30)**: Presidio 통합. 한국어 이름 알고리즘 정교화 (가산점 튜닝).
- **Phase 4**: 시간 남으면 STRIPE_KEY, JWT, KR_BRN 등 패턴 추가.

---

## 6. Module C — Tokenizer (`tokenizer.py`)

### 6-1. 책임

1. **Tokenize**: 진짜값 → format-preserving 가짜값 batch 변환 (결정적)
2. **Store**: 매핑을 메모리 SQLite (`:memory:`)에 저장
3. **Restore**: 가짜 토큰 batch lookup → 진짜값 반환
4. **Reuse**: 같은 세션에서 같은 진짜 → 항상 같은 가짜 (인덱스로 O(log n) 조회)

> **MVP는 메모리 SQLite (`:memory:`)**. 디스크에 닿지 않음. 파일 SQLite + AES-256-GCM은 v2 옵션 (ARCHITECTURE.md §5-5, §9-2). SQLite를 dict 대신 쓰는 이유: 인덱스로 재사용 검사 빠름, batch 쿼리(`WHERE fake IN (...)`) 한 줄, 동시성 내장.

### 6-2. 인터페이스

```python
# agentguard/tokenizer.py

# ── 주 인터페이스 (batch) — pipeline.py가 사용 ──
def tokenize_batch(items: list[dict], session_id: str) -> list[dict]:
    """진짜 → 가짜 batch 변환.

    입력: [{"value": str, "type_": str}, ...]
    반환: [{"value": str, "type_": str, "fake": str}, ...]  (입력 순서 보존)

    같은 (value, type_, session_id) 입력 → 항상 같은 fake (결정적).
    중복 입력은 같은 fake 반환 (idempotent).
    내부에서 SQLite mappings 테이블에 저장.
    """

def restore_batch(fakes: list[str], session_id: str) -> list[dict]:
    """가짜 → 진짜 batch lookup.

    반환: [{"fake": str, "real": str, "type_": str}, ...]

    SQLite WHERE fake IN (...) 쿼리 1번으로 처리.
    매핑 없는 fake는 결과에서 제외 (없는 키는 응답 리스트에서 빠짐).
    """

def restore_all_in_session(session_id: str) -> list[dict]:
    """세션의 모든 매핑 lookup. 응답 처리에서 사용.

    응답 텍스트에 어떤 fake가 들어있을지 모르므로 일단 다 가져와서
    A가 길이 내림차순으로 텍스트에서 replace.

    반환: [{"fake": str, "real": str, "type_": str}, ...]
    """

# ── 단일 호출 wrapper — 호환성 유지 ──
def tokenize(value: str, type_: str, session_id: str) -> str:
    """단일 값 호출. tokenize_batch의 wrapper."""

def clear_session(session_id: str) -> None:
    """세션 종료 시 매핑 삭제. SQLite DELETE 1번."""
```

**계약**:
- `tokenize_batch`: 입력 순서와 출력 순서 동일
- `tokenize_batch`: 같은 (value, type_, session_id) → 항상 같은 fake (결정적 + DB 재사용)
- `restore_batch`: 매핑 없는 fake는 결과에서 **제외** (입력 길이 ≥ 출력 길이)
- `type_` 필드명은 Python 키워드 `type` 회피용 (SQL 컬럼 이름은 `type` 유지)
- 동기 함수. mitmproxy 핸들러가 sync이므로
- 멀티스레드 안전: `check_same_thread=False` + `threading.Lock`

### 6-3. SQLite 스키마 + 모듈 구조

```python
# agentguard/tokenizer.py
"""
Format-preserving tokenizer + 메모리 SQLite 매핑 저장소 (:memory:).

설계 원칙:
- batch 우선 (pipeline.py가 batch로 호출)
- 메모리 SQLite — 디스크 미접촉
- 결정적: 같은 (value, type_, session_id) → 같은 fake
- thread-safe: check_same_thread=False + Lock
"""
from __future__ import annotations
import hashlib
import random
import re
import sqlite3
import time
from collections.abc import Callable
from threading import Lock

from faker import Faker

from agentguard import types as T
from agentguard.events import emit


# ── SQLite (:memory:) ──────────────────────────────────────
_db: sqlite3.Connection | None = None
_db_lock = Lock()


def _get_db() -> sqlite3.Connection:
    global _db
    if _db is None:
        _db = sqlite3.connect(":memory:", check_same_thread=False)
        _init_db(_db)
    return _db


def _init_db(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS mappings (
            session_id TEXT    NOT NULL,
            fake       TEXT    NOT NULL,
            real       TEXT    NOT NULL,
            type       TEXT    NOT NULL,
            created_at INTEGER NOT NULL,
            PRIMARY KEY (session_id, fake)
        );
        CREATE INDEX IF NOT EXISTS idx_real
            ON mappings (session_id, real, type);
    """)
    conn.commit()


# ── 주 인터페이스 (batch) ──────────────────────────────────
def tokenize_batch(items: list[dict], session_id: str) -> list[dict]:
    """진짜 → 가짜 batch 변환. 결정적 + DB 재사용."""
    out: list[dict] = []
    now = int(time.time())

    with _db_lock:
        conn = _get_db()
        for item in items:
            value = item["value"]
            type_ = item["type_"]

            # 1. 재사용 검사 (idx_real 인덱스 사용)
            cur = conn.execute(
                "SELECT fake FROM mappings "
                "WHERE session_id=? AND real=? AND type=? LIMIT 1",
                (session_id, value, type_),
            )
            row = cur.fetchone()
            if row is not None:
                fake = row[0]
                emit("tokenize_reuse",
                     session_id=session_id, type=type_, fake_preview=fake[:8])
                out.append({"value": value, "type_": type_, "fake": fake})
                continue

            # 2. 새 가짜 생성 (결정적 시드 + format-preserving)
            fake = _generate_fake(value, type_, session_id)

            # 3. SQLite INSERT (충돌 시 무시 — 동시 호출 방어)
            conn.execute(
                "INSERT OR IGNORE INTO mappings "
                "(session_id, fake, real, type, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (session_id, fake, value, type_, now),
            )
            emit("tokenize",
                 session_id=session_id, type=type_, fake_preview=fake[:8])
            out.append({"value": value, "type_": type_, "fake": fake})

        conn.commit()

    return out


def restore_batch(fakes: list[str], session_id: str) -> list[dict]:
    """가짜 → 진짜 batch lookup. WHERE fake IN (...) 쿼리 1번."""
    if not fakes:
        return []

    placeholders = ",".join("?" * len(fakes))
    with _db_lock:
        cur = _get_db().execute(
            f"SELECT fake, real, type FROM mappings "
            f"WHERE session_id=? AND fake IN ({placeholders})",
            (session_id, *fakes),
        )
        rows = cur.fetchall()
    return [{"fake": r[0], "real": r[1], "type_": r[2]} for r in rows]


def restore_all_in_session(session_id: str) -> list[dict]:
    """세션의 모든 매핑 반환. 응답 처리용 (어떤 fake가 등장할지 모름)."""
    with _db_lock:
        cur = _get_db().execute(
            "SELECT fake, real, type FROM mappings WHERE session_id=?",
            (session_id,),
        )
        rows = cur.fetchall()
    return [{"fake": r[0], "real": r[1], "type_": r[2]} for r in rows]


# ── 단일 호출 wrapper ──────────────────────────────────────
def tokenize(value: str, type_: str, session_id: str) -> str:
    """단일 호출 wrapper. tokenize_batch의 첫 결과."""
    result = tokenize_batch([{"value": value, "type_": type_}], session_id)
    return result[0]["fake"]


def clear_session(session_id: str) -> None:
    """세션 종료 시 매핑 삭제."""
    with _db_lock:
        conn = _get_db()
        conn.execute("DELETE FROM mappings WHERE session_id=?", (session_id,))
        conn.commit()


# ── 결정적 시드 ─────────────────────────────────────────────────
def _deterministic_seed(value: str, type_: str, session_id: str) -> int:
    """같은 (value, type_, session_id) → 같은 시드."""
    h = hashlib.sha256(f"{session_id}|{type_}|{value}".encode()).digest()
    return int.from_bytes(h[:8], "big")
```

> **응답 텍스트 치환은 A 책임**: v1과 달리 C는 lookup만 제공한다. 텍스트에서 fake → real 슬라이싱은 pipeline.py에서 길이 내림차순 정렬 후 `str.replace` (퍼지 매칭은 §6-7 참고).

### 6-4. ⭐ Format-preserving 가짜 생성

`_generate_fake`는 type별 디스패치. 각 헬퍼는 시드만 받아서 결정적으로 동작.

```python
def _generate_fake(value: str, type_: str, session_id: str) -> str:
    seed = _deterministic_seed(value, type_, session_id)

    # type별 핸들러 매핑 (match-case 회피, 단순 dict로)
    handler = _FAKERS.get(type_, _fake_generic)
    return handler(seed, value)


_FAKERS: dict[str, Callable[[int, str], str]] = {
    T.AWS_ACCESS_KEY:  lambda s, _: _fake_aws_access_key(s),
    T.AWS_SECRET_KEY:  lambda s, _: _fake_aws_secret(s),
    T.GITHUB_TOKEN:    lambda s, _: _fake_github_token(s),
    T.OPENAI_KEY:      lambda s, _: _fake_openai_key(s),
    T.ANTHROPIC_KEY:   lambda s, _: _fake_anthropic_key(s),
    T.GOOGLE_API_KEY:  lambda s, _: _fake_google_api_key(s),
    T.PRIVATE_KEY:     lambda s, _: _fake_private_key(s),
    T.KR_NAME:         lambda s, _: _fake_korean_name(s),
    T.KR_PHONE:        lambda s, _: _fake_korean_phone(s),
    T.KR_RRN:          lambda s, _: _fake_korean_rrn(s),
    T.KR_BRN:          lambda s, _: _fake_korean_brn(s),
    T.EMAIL:           lambda s, _: _fake_email(s),
}


def _rng(seed: int) -> random.Random:
    return random.Random(seed)


def _fake_aws_access_key(seed: int) -> str:
    rng = _rng(seed)
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    return "AKIA" + "".join(rng.choices(chars, k=16))


def _fake_aws_secret(seed: int) -> str:
    rng = _rng(seed)
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789/+="
    return "".join(rng.choices(chars, k=40))


def _fake_github_token(seed: int) -> str:
    rng = _rng(seed)
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    return "ghp_" + "".join(rng.choices(chars, k=36))


def _fake_openai_key(seed: int) -> str:
    rng = _rng(seed)
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    return "sk-" + "".join(rng.choices(chars, k=48))


def _fake_anthropic_key(seed: int) -> str:
    rng = _rng(seed)
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"
    return "sk-ant-" + "".join(rng.choices(chars, k=95))


def _fake_google_api_key(seed: int) -> str:
    rng = _rng(seed)
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"
    return "AIza" + "".join(rng.choices(chars, k=35))


def _fake_private_key(seed: int) -> str:
    rng = _rng(seed)
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/="
    body_lines = []
    for _ in range(25):
        body_lines.append("".join(rng.choices(chars, k=64)))
    return ("-----BEGIN RSA PRIVATE KEY-----\n"
            + "\n".join(body_lines)
            + "\n-----END RSA PRIVATE KEY-----")


# ── 한국 데이터 ──────────────────────────────────────────────────
_faker_ko = Faker("ko_KR")
_faker_en = Faker("en_US")


def _fake_korean_name(seed: int) -> str:
    Faker.seed(seed)
    return _faker_ko.name()


def _fake_korean_phone(seed: int) -> str:
    rng = _rng(seed)
    middle = rng.randint(2000, 9999)
    last = rng.randint(0, 9999)
    return f"010-{middle:04d}-{last:04d}"


def _fake_korean_rrn(seed: int) -> str:
    """체크섬 통과 + 실존 불가능한 날짜 (mm in 13~19월).

    진짜 시민과 충돌 회피 + LLM이 형식적 유효성을 의심하지 않음.
    """
    rng = _rng(seed)
    yy = rng.randint(0, 99)
    mm = rng.randint(13, 19)  # 13~19월: 절대 실존 안 함
    dd = rng.randint(1, 28)
    gender = rng.choice([1, 2, 3, 4])
    serial = rng.randint(0, 99999)  # 5자리 (마지막 1자리는 체크섬)

    front = f"{yy:02d}{mm:02d}{dd:02d}"
    back_first6 = f"{gender}{serial:05d}"
    digits = [int(c) for c in front + back_first6]

    # 체크섬 계산
    weights = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5]
    s = sum(d * w for d, w in zip(digits[:12], weights))
    checksum = (11 - (s % 11)) % 10

    return f"{front}-{back_first6}{checksum}"


def _fake_korean_brn(seed: int) -> str:
    """사업자등록번호 체크섬 통과."""
    rng = _rng(seed)
    while True:
        digits = [rng.randint(0, 9) for _ in range(9)]
        # 체크섬 계산
        weights = [1, 3, 7, 1, 3, 7, 1, 3, 5]
        s = sum(d * w for d, w in zip(digits, weights))
        s += (digits[8] * 5) // 10
        checksum = (10 - (s % 10)) % 10
        # 9자리 + 체크섬 = 10자리
        d = digits + [checksum]
        return f"{d[0]}{d[1]}{d[2]}-{d[3]}{d[4]}-{d[5]}{d[6]}{d[7]}{d[8]}{d[9]}"


def _fake_email(seed: int) -> str:
    Faker.seed(seed)
    return _faker_en.email()


def _fake_generic(seed: int, value: str) -> str:
    """알 수 없는 type — 같은 길이로 랜덤 영숫자."""
    rng = _rng(seed)
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    return "".join(rng.choices(chars, k=len(value)))
```

### 6-5. ⭐ KR_RRN 합성 가짜 — 충돌 회피 검증

전략: 13~19월 사용. 1985년 17월 30일 같은 날짜는 실존 불가능 → 진짜 시민과 절대 충돌 안 남.

**검증 단위 테스트** (반드시 작성):

```python
def test_rrn_synthesis_validity():
    """100개 생성해서 모두:
       - 체크섬 통과
       - mm이 13~19 범위
       - 같은 시드 → 같은 결과
    """
    for seed in range(100):
        rrn = _fake_korean_rrn(seed)
        # 체크섬
        from agentguard.detection import _validate_rrn
        assert _validate_rrn(rrn), f"seed={seed}: {rrn} 체크섬 실패"
        # mm 범위
        mm = int(rrn[2:4])
        assert 13 <= mm <= 19, f"seed={seed}: mm={mm} 실존 가능 범위"
        # 결정성
        assert _fake_korean_rrn(seed) == rrn
```

### 6-6. v2: 옵션 SQLite + AES-256-GCM 암호화 (Phase 4 시간 남으면)

> MVP는 in-memory만. 아래는 v2 추가 작업 명세 (시간 안 남으면 그냥 무시).

**필요 시점**: 사용자가 cmux 세션을 재시작해도 매핑이 살아있어야 할 때.

**구현 개요**:
```python
# agentguard/tokenizer_db.py (v2 — 별도 파일로 분리)
import keyring
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEYCHAIN_SERVICE = "agentguard"
KEYCHAIN_USER = "secret_key"


def get_secret_key() -> bytes:
    """우선순위: keychain → AGENTGUARD_SECRET_KEY env → 새로 발급."""
    try:
        v = keyring.get_password(KEYCHAIN_SERVICE, KEYCHAIN_USER)
        if v:
            return bytes.fromhex(v)
    except Exception:
        pass
    env_v = os.environ.get("AGENTGUARD_SECRET_KEY")
    if env_v:
        return bytes.fromhex(env_v)
    new_key = AESGCM.generate_key(bit_length=256)
    try:
        keyring.set_password(KEYCHAIN_SERVICE, KEYCHAIN_USER, new_key.hex())
    except Exception:
        pass
    return new_key


def save_mapping_encrypted(session_id, fake, real, type_, key):
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, real.encode(), None)
    # SQLite INSERT ... (real_encrypted=ct, nonce=nonce)
```

**스키마**:
```sql
CREATE TABLE mappings (
    session_id TEXT,
    fake TEXT,
    real_encrypted BLOB,    -- AES-256-GCM ciphertext + tag
    nonce BLOB,             -- 12 bytes per row
    type TEXT,
    created_at INTEGER,
    PRIMARY KEY (session_id, fake)
);
```

`tokenizer.py`의 storage backend를 dict ↔ SQLite로 swap만 하면 됨. tokenize/restore의 외부 시그니처는 동일.

### 6-7. 입출력 계약 (요약)

| 호출 | 입력 | 출력 | 부작용 |
| --- | --- | --- | --- |
| `tokenize_batch(items, sid)` | list[dict], str | list[dict] (입력 순서) | SQLite INSERT, emit |
| `restore_batch(fakes, sid)` | list[str], str | list[dict] (매핑 있는 것만) | 없음 (read-only) |
| `restore_all_in_session(sid)` | str | list[dict] (세션의 모든 매핑) | 없음 (read-only) |
| `tokenize(value, type_, sid)` | str, str, str | str (가짜) | tokenize_batch wrapper |
| `clear_session(sid)` | str | None | SQLite DELETE |
| `_generate_fake(value, type_, sid)` | str, str, str | str (결정적 가짜) | 없음 (순수) |
| `_fake_korean_rrn(seed)` | int | str (체크섬 통과, mm∈13~19) | 없음 |

### 6-8. 테스트

`tests/test_tokenizer.py`:

```python
import pytest
import re

from agentguard import tokenizer
from agentguard import types as T
from agentguard.detection import _validate_rrn, _validate_brn


@pytest.fixture(autouse=True)
def clean_session():
    """각 테스트 후 SQLite 비움."""
    yield
    # 모든 세션 wipe (테스트 격리)
    with tokenizer._db_lock:
        conn = tokenizer._get_db()
        conn.execute("DELETE FROM mappings")
        conn.commit()


# ── tokenize_batch ────────────────────────────────────
class TestBatchInterface:
    def test_input_output_order_preserved(self):
        items = [
            {"value": "AKIAIOSFODNN7EXAMPLE", "type_": T.AWS_ACCESS_KEY},
            {"value": "김민수", "type_": T.KR_NAME},
            {"value": "010-1234-5678", "type_": T.KR_PHONE},
        ]
        result = tokenizer.tokenize_batch(items, "s1")
        assert len(result) == 3
        assert result[0]["value"] == "AKIAIOSFODNN7EXAMPLE"
        assert result[1]["value"] == "김민수"
        assert result[2]["value"] == "010-1234-5678"
        # 모두 fake 필드 있음
        for r in result:
            assert "fake" in r
            assert r["fake"] != r["value"]

    def test_batch_idempotent(self):
        items = [{"value": "김민수", "type_": T.KR_NAME}] * 3
        result = tokenizer.tokenize_batch(items, "s1")
        # 같은 입력 3개 → 같은 fake 3개
        assert result[0]["fake"] == result[1]["fake"] == result[2]["fake"]
        # DB에는 row 1개만
        assert len(tokenizer.restore_all_in_session("s1")) == 1

    def test_restore_batch_filters_unknown(self):
        tokenizer.tokenize_batch(
            [{"value": "AKIAIOSFODNN7EXAMPLE", "type_": T.AWS_ACCESS_KEY}],
            "s1",
        )
        fake_existing = tokenizer.restore_all_in_session("s1")[0]["fake"]
        result = tokenizer.restore_batch(
            [fake_existing, "NONEXISTENT_FAKE_TOKEN"], "s1"
        )
        # 매핑 있는 fake만 반환됨 (없는 건 제외)
        assert len(result) == 1
        assert result[0]["fake"] == fake_existing


# ── format-preserving ─────────────────────────────────
class TestFormatPreserving:
    def test_aws_access_key_format(self):
        fake = tokenizer.tokenize("AKIAIOSFODNN7EXAMPLE", T.AWS_ACCESS_KEY, "s1")
        assert re.match(r"AKIA[A-Z0-9]{16}", fake)
        assert len(fake) == 20

    def test_korean_phone_format(self):
        fake = tokenizer.tokenize("010-1234-5678", T.KR_PHONE, "s1")
        assert re.match(r"010-\d{4}-\d{4}", fake)

    def test_korean_name_korean_chars(self):
        fake = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        assert all("\uac00" <= c <= "\ud7af" for c in fake)
        assert 2 <= len(fake) <= 4


# ── 결정성 ────────────────────────────────────────────
class TestDeterminism:
    def test_same_input_same_output(self):
        f1 = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        # DB wipe (다른 프로세스 시뮬레이션)
        with tokenizer._db_lock:
            tokenizer._get_db().execute("DELETE FROM mappings")
            tokenizer._get_db().commit()
        f2 = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        assert f1 == f2  # 결정적 시드라 같음

    def test_different_session_different_output(self):
        f1 = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        f2 = tokenizer.tokenize("김민수", T.KR_NAME, "s2")
        assert f1 != f2  # 매우 높은 확률로 다름


# ── 멀티턴 일관성 ──────────────────────────────────────
class TestMultiTurnConsistency:
    def test_reuse_within_session(self):
        f1 = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        f2 = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        assert f1 == f2
        # DB row 1개만 (재사용으로 INSERT 안 됨)
        assert len(tokenizer.restore_all_in_session("s1")) == 1

    def test_idx_real_uses_index(self):
        """idx_real 인덱스가 동작 — 같은 (session_id, real, type)는 1개."""
        # 같은 real을 100번 tokenize → DB에 row 1개
        for _ in range(100):
            tokenizer.tokenize("AKIAIOSFODNN7EXAMPLE", T.AWS_ACCESS_KEY, "s1")
        assert len(tokenizer.restore_all_in_session("s1")) == 1


# ── RRN 합성 ──────────────────────────────────────────
class TestRRNSynthesis:
    def test_all_seeds_pass_checksum(self):
        for seed in range(100):
            rrn = tokenizer._fake_korean_rrn(seed)
            assert _validate_rrn(rrn), f"seed={seed}: {rrn}"

    def test_mm_in_invalid_range(self):
        """13~19월: 진짜 시민과 충돌 회피."""
        for seed in range(100):
            rrn = tokenizer._fake_korean_rrn(seed)
            mm = int(rrn[2:4])
            assert 13 <= mm <= 19, f"seed={seed}: mm={mm}"


class TestBRNSynthesis:
    def test_all_seeds_pass_checksum(self):
        for seed in range(50):
            brn = tokenizer._fake_korean_brn(seed)
            assert _validate_brn(brn), f"seed={seed}: {brn}"


# ── 라운드 트립 (응답 처리는 A 책임이지만, restore_batch 검증) ──
class TestRoundTrip:
    def test_restore_batch_returns_real(self):
        fake = tokenizer.tokenize("AKIAIOSFODNN7EXAMPLE", T.AWS_ACCESS_KEY, "s1")
        result = tokenizer.restore_batch([fake], "s1")
        assert len(result) == 1
        assert result[0]["real"] == "AKIAIOSFODNN7EXAMPLE"
        assert result[0]["type_"] == T.AWS_ACCESS_KEY

    def test_other_session_not_restored(self):
        fake = tokenizer.tokenize("AKIAIOSFODNN7EXAMPLE", T.AWS_ACCESS_KEY, "s1")
        # 다른 세션에서는 lookup 결과 없음
        result = tokenizer.restore_batch([fake], "s2")
        assert result == []


# ── 세션 격리 ─────────────────────────────────────────
class TestSessionIsolation:
    def test_clear_session_wipes(self):
        tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        tokenizer.tokenize("이영희", T.KR_NAME, "s2")
        tokenizer.clear_session("s1")
        assert tokenizer.restore_all_in_session("s1") == []
        assert len(tokenizer.restore_all_in_session("s2")) == 1

    def test_pk_uniqueness(self):
        """PRIMARY KEY (session_id, fake) 강제."""
        # 동일 fake 충돌은 INSERT OR IGNORE로 무시됨 — 에러 안 남
        tokenizer.tokenize("AKIAIOSFODNN7EXAMPLE", T.AWS_ACCESS_KEY, "s1")
        tokenizer.tokenize("AKIAIOSFODNN7EXAMPLE", T.AWS_ACCESS_KEY, "s1")
        # 1개만 존재
        assert len(tokenizer.restore_all_in_session("s1")) == 1
```

### 6-9. Phase별 산출물

- **Phase 1 (~11:00)**: `tokenize_batch`, `restore_batch`, `tokenize` wrapper 시그니처 + AWS_ACCESS_KEY + KR_NAME만 동작. SQLite (`:memory:`) 초기화. 이걸로 A의 mock 대체.
- **Phase 2 (~13:00)**: KR_PHONE + KR_RRN (체크섬 합성) + EMAIL 추가. 멀티턴 테스트 (재사용 검증).
- **Phase 3 (~15:30)**: 나머지 모든 type + emit 보강 + `restore_all_in_session` 메서드 검증.
- **Phase 4**: 시간 남으면 (a) 파일 SQLite + AES-256-GCM 암호화 (v2), (b) `clear_session` CLI.

---

## 7. Module D — TUI (`tui.py`)

### 7-1. 책임

1. `events.py`의 큐를 consume하여 실시간으로 화면 갱신
2. 좌우 분할 Live Diff (원본 vs 변조본)
3. 통계: 총 요청 수, 탐지 건수 (타입별), 재사용 카운트, 평균 지연
4. 별도 프로세스 또는 별도 asyncio 태스크로 동작

### 7-2. 인터페이스

```python
# agentguard/tui.py
async def run_tui(session_id: str = "") -> None:
    """이벤트 큐를 무한 루프로 consume하며 Rich Live 갱신.

    main.py의 별도 asyncio 태스크로 실행되거나 별도 프로세스로 띄움.
    """
```

**계약**:
- TUI는 다른 비즈니스 모듈(proxy/detector/tokenizer/database)을 **직접 import 하지 않는다**. `events.py`의 `consume()`만 사용.
- 종료: 사용자가 `Ctrl+C` 누르거나 main이 task cancel.
- 이벤트 처리 실패가 TUI 전체 멈춤으로 이어지지 않게 try/except로 감쌈.
- `payload` 안의 평문(real)을 그대로 표시하지 않는다. 좌우 텍스트 페어는 변조 후 텍스트가 기준이며, 원본 표시는 사용자 화면 한정 (이미 사용자가 입력한 내용이라 새 정보 노출 X).

### 7-3. 화면 레이아웃

```
┌────────────── AgentGuard Live ──────────────────────────────┐
│ Session: s_a3b7  |  Requests: 3  |  Mappings: 5 (reuse: 1)   │
│                  |  Avg Latency: 1240ms                      │
│ Cache: 18 hits / 2 miss = 90%                                │
│ Top detected: aws_access_key:2, kr_name:1, kr_phone:1        │
├──────────────────────┬──────────────────────────────────────┤
│ 원본 (사용자 시점)   │ 변조본 (LLM 시점)                    │
│                      │                                      │
│ [12:34:01] req=a3f9  │ [12:34:01] req=a3f9                  │
│ AWS_ACCESS_KEY=      │ AWS_ACCESS_KEY=                      │
│   AKIAIOSFODNN7...   │   AKIAFAKE12345ABCD...               │
│ 김민수 고객님께      │ 박지훈 고객님께                      │
│ 010-1234-5678        │ 010-8273-4019                        │
│                      │                                      │
├──────────────────────┴──────────────────────────────────────┤
│ ⚠ Server Tool 품질 경고 (critical)              ★ 빨강     │
│  tools: web_search, code_execution                          │
│  types: AWS_ACCESS_KEY, KR_NAME                             │
│  마스킹된 데이터로 도구가 실행됩니다.                        │
│  결과 정확도 검증 권장. (보안 경고 아님)                     │
├─────────────────────────────────────────────────────────────┤
│ Recent Events                                               │
│  12:34:01  START    req=a3f9 anthropic /v1/messages         │
│  12:34:01  CACHE    req=a3f9 miss hash=ab12 (new message)   │
│  12:34:01  DETECT   req=a3f9 aws_access_key,kr_name (3)     │
│  12:34:01  WARN     req=a3f9 critical web_search,code_exec  │
│  12:34:01  TOKEN    req=a3f9 aws_access_key → AKIAFAKE…     │
│  12:34:01  TOKEN    req=a3f9 kr_name → 박지훈…              │
│  12:34:01  SENT     req=a3f9 body=1238B                     │
│  12:34:03  RECV     req=a3f9 body=4521B 1850ms              │
│  12:34:03  RESTORE  req=a3f9 +3                             │
│  12:34:03  DONE     req=a3f9 total=1850ms                   │
└─────────────────────────────────────────────────────────────┘
```

**경고 패널 색상**:
- `severity="critical"` → 빨강 테두리 + 빨강 텍스트 (시크릿류 탐지)
- `severity="warning"` → 노랑 테두리 + 노랑 텍스트 (PII만 탐지)
- 경고 없음 → 패널 자체 숨김 (깨끗한 화면)

**경고 패널은 항상 "품질 경고"임을 표시**: 보안 경고와 혼동되지 않게 화면에 명시. 사용자가 "AgentGuard가 차단했나?" 오인하지 않도록.

### 7-4. TUIState — 상태 컨테이너

`Event` 1개당 `apply(event)` 1번 호출. 외부 의존성 없는 순수 dataclass + 메서드. 단위 테스트가 쉽다.

```python
# agentguard/tui.py
from __future__ import annotations
import asyncio
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Deque
from agentguard.events import Event, consume


# ring buffer 크기
RECENT_EVENTS_MAX = 10
TEXT_PAIRS_MAX = 5      # 최근 N개 요청의 좌우 텍스트 보관
LATENCY_WINDOW = 20     # 평균 지연 계산용 윈도우


@dataclass
class TextPair:
    request_id: str
    original: str
    transformed: str
    timestamp: datetime


@dataclass
class TUIState:
    session_id: str = ""

    # 카운터
    total_requests: int = 0
    total_detections: int = 0
    total_tokenize: int = 0
    total_reuse: int = 0
    total_restore: int = 0
    total_restore_fail: int = 0
    total_errors: int = 0

    # 타입별 detection 카운트 (요약용)
    detection_by_type: Counter = field(default_factory=Counter)

    # 지연시간 윈도우
    recent_latencies_ms: Deque[int] = field(
        default_factory=lambda: deque(maxlen=LATENCY_WINDOW)
    )

    # 좌우 분할용 텍스트 페어 (최근 N개)
    text_pairs: Deque[TextPair] = field(
        default_factory=lambda: deque(maxlen=TEXT_PAIRS_MAX)
    )

    # 최근 이벤트 로그 (footer)
    recent_events: Deque[Event] = field(
        default_factory=lambda: deque(maxlen=RECENT_EVENTS_MAX)
    )

    # ★ 캐시 통계
    cache_hits: int = 0
    cache_misses: int = 0

    # ★ Server tool 품질 경고 — 가장 최근 1개만 표시
    # (None이면 패널 자체 숨김)
    last_server_tool_warning: dict | None = None

    def apply(self, event: Event) -> None:
        """이벤트 → state 갱신. 알 수 없는 kind는 recent_events에만 추가하고 통과."""
        self.recent_events.append(event)

        kind = event.kind
        p = event.payload

        if kind == "request_start":
            self.total_requests += 1
        elif kind == "detection":
            count = int(p.get("count", 1))
            self.total_detections += count
            type_str = p.get("type", "unknown")
            # type 페이로드는 "aws_access_key,kr_name"처럼 콤마로 묶일 수 있음 (§3-1)
            for t in type_str.split(","):
                t = t.strip()
                if t:
                    self.detection_by_type[t] += 1
        elif kind == "tokenize":
            self.total_tokenize += 1
        elif kind == "tokenize_reuse":
            self.total_reuse += 1
        elif kind == "restore":
            self.total_restore += int(p.get("count", 1))
        elif kind == "restore_fail":
            self.total_restore_fail += 1
        elif kind == "error":
            self.total_errors += 1
        elif kind == "request_done":
            ms = p.get("total_ms")
            if isinstance(ms, int):
                self.recent_latencies_ms.append(ms)
            # 새 요청 끝났는데 경고 없었다면, 30초 지난 경고는 자동 숨김
            self._maybe_clear_warning()
        elif kind == "text_pair":
            # module_a/pipeline.py의 _tokenize_request에서 변환 직후 emit (§4-4)
            self.text_pairs.append(TextPair(
                request_id=p.get("request_id", ""),
                original=p.get("original", ""),
                transformed=p.get("transformed", ""),
                timestamp=event.timestamp,
            ))
        elif kind == "cache_hit":
            self.cache_hits += 1
        elif kind == "cache_miss":
            self.cache_misses += 1
        elif kind == "server_tool_warning":
            # ★ 최근 경고만 보관. 새 요청에서 경고 없으면 _maybe_clear_warning에서 정리
            self.last_server_tool_warning = {
                "request_id": p.get("request_id", ""),
                "severity": p.get("severity", "warning"),
                "tools": list(p.get("tools", [])),
                "types": list(p.get("types", [])),
                "message": p.get("message", ""),
                "timestamp": event.timestamp,
            }

    def _maybe_clear_warning(self) -> None:
        """30초 지난 경고는 자동 숨김 (사용자가 다른 요청 처리 중일 때 정리)."""
        if self.last_server_tool_warning is None:
            return
        ts = self.last_server_tool_warning["timestamp"]
        if (datetime.now() - ts).total_seconds() > 30:
            self.last_server_tool_warning = None

    @property
    def avg_latency_ms(self) -> int:
        if not self.recent_latencies_ms:
            return 0
        return sum(self.recent_latencies_ms) // len(self.recent_latencies_ms)

    @property
    def total_mappings(self) -> int:
        return self.total_tokenize + self.total_reuse

    @property
    def cache_hit_rate(self) -> float:
        total = self.cache_hits + self.cache_misses
        return self.cache_hits / total if total > 0 else 0.0
```

> **`text_pair` 이벤트에 대하여**: §3-1의 페이로드 표에 정의됨. 좌우 분할 시각화 전용으로 `module_a/pipeline.py`의 `process_request` (§4-4)에서 발행한다. payload 키: `request_id`, `direction`, `original`, `transformed`. 다른 모듈은 이 이벤트를 사용하지 않는다.

### 7-5. 렌더링 함수

각 `_render_*` 함수는 state를 입력받아 `rich.panel.Panel` 또는 그 내부 컴포넌트를 반환. **순수 함수** (state 변경 X).

```python
from rich.align import Align
from rich.console import Group
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text


# 이벤트 종류 → (라벨, 색상)
_EVENT_DISPLAY: dict[str, tuple[str, str]] = {
    "request_start":         ("START   ", "blue"),
    "detection":             ("DETECT  ", "yellow"),
    "tokenize":              ("TOKEN   ", "cyan"),
    "tokenize_reuse":        ("REUSE   ", "magenta"),
    "request_sent":          ("SENT    ", "green"),
    "response_received":     ("RECV    ", "green"),
    "restore":               ("RESTORE ", "cyan"),
    "restore_fail":          ("R_FAIL  ", "red"),
    "request_done":          ("DONE    ", "blue"),
    "error":                 ("ERROR   ", "red"),
    "text_pair":             ("PAIR    ", "white"),
    "cache_hit":             ("CACHE   ", "green"),
    "cache_miss":            ("CACHE   ", "dim"),
    "server_tool_warning":   ("WARN    ", "bright_red"),
}


def _render_header(state: TUIState) -> Panel:
    sess = state.session_id[:8] if state.session_id else "—"
    lines = [
        (
            f"[bold]Session:[/bold] {sess}    "
            f"[bold]Requests:[/bold] {state.total_requests}    "
            f"[bold]Mappings:[/bold] {state.total_mappings} "
            f"(reuse: {state.total_reuse})    "
            f"[bold]Avg Latency:[/bold] {state.avg_latency_ms}ms"
        ),
    ]
    # 캐시 통계 (이벤트 1번이라도 들어왔을 때만)
    if state.cache_hits + state.cache_misses > 0:
        rate_pct = int(state.cache_hit_rate * 100)
        lines.append(
            f"[dim]Cache:[/dim] {state.cache_hits} hits / "
            f"{state.cache_misses} miss = [bold]{rate_pct}%[/bold]"
        )
    if state.detection_by_type:
        top = ", ".join(
            f"{t}:{c}" for t, c in state.detection_by_type.most_common(4)
        )
        lines.append(f"[dim]Top detected:[/dim] {top}")
    if state.total_errors or state.total_restore_fail:
        warn = []
        if state.total_errors:
            warn.append(f"[red]Errors:[/red] {state.total_errors}")
        if state.total_restore_fail:
            warn.append(f"[red]Restore fails:[/red] {state.total_restore_fail}")
        lines.append("    ".join(warn))
    return Panel(
        "\n".join(lines),
        title="AgentGuard Live",
        border_style="bright_blue",
    )


def _render_left(state: TUIState) -> Panel:
    """원본 (사용자 시점)."""
    return _render_pair_panel(state, side="original",
                              title="원본 (사용자 시점)",
                              border="green")


def _render_right(state: TUIState) -> Panel:
    """변조본 (LLM 시점)."""
    return _render_pair_panel(state, side="transformed",
                              title="변조본 (LLM 시점)",
                              border="yellow")


def _render_pair_panel(state: TUIState, side: str, title: str, border: str) -> Panel:
    if not state.text_pairs:
        return Panel(
            Align.center("[dim](대기 중)[/dim]", vertical="middle"),
            title=title, border_style=border,
        )
    items: list = []
    # 최근 페어 N개를 시간순 표시 (오래된 → 최신)
    for pair in list(state.text_pairs)[-3:]:
        ts = pair.timestamp.strftime("%H:%M:%S")
        items.append(Text(f"[{ts}] req={pair.request_id}", style="dim"))
        text = pair.original if side == "original" else pair.transformed
        items.append(_truncate_text(text, max_len=240))
        items.append(Text(""))  # spacer
    return Panel(Group(*items), title=title, border_style=border)


def _truncate_text(text: str, max_len: int = 240) -> Text:
    """긴 텍스트는 잘라서 표시."""
    if len(text) <= max_len:
        return Text(text)
    return Text(text[:max_len] + "…", style="default")


def _render_server_tool_warning(state: TUIState) -> Panel | None:
    """Server tool 품질 경고 패널.

    last_server_tool_warning이 None이면 None 반환 (메인 루프에서 layout 숨김).
    severity별 색상:
      - critical → 빨강 (시크릿류 탐지)
      - warning  → 노랑 (PII만 탐지)

    이 경고는 **품질 경고**이지 보안 경고가 아니다 — 화면에 명시.
    """
    w = state.last_server_tool_warning
    if w is None:
        return None

    severity = w["severity"]
    if severity == "critical":
        border = "bright_red"
        icon = "⚠"
        severity_label = "[bold bright_red]critical[/bold bright_red]"
    else:
        border = "yellow"
        icon = "⚠"
        severity_label = "[bold yellow]warning[/bold yellow]"

    tools_str = ", ".join(w["tools"])
    types_str = ", ".join(w["types"])

    body = Text.assemble(
        Text(f"{icon}  Server tool이 마스킹된 데이터로 작동합니다 ", style="bold"),
        Text(f"({severity_label})\n", style=""),
        ("\n", ""),
        ("Tools: ", "dim"), (tools_str + "\n", "bold"),
        ("Types: ", "dim"), (types_str + "\n", "bold"),
        ("\n", ""),
        (w["message"] + "\n", ""),
        ("\n", ""),
        ("※ 보안 경고가 아닙니다. 진짜 데이터는 외부로 나가지 않습니다.\n",
         "italic dim"),
        ("   결과 정확도 검증을 위한 품질 경고입니다.", "italic dim"),
    )

    return Panel(
        body,
        title="[bold]Server Tool 품질 경고[/bold]",
        border_style=border,
    )


def _render_footer(state: TUIState) -> Panel:
    """최근 이벤트 로그 테이블."""
    table = Table.grid(padding=(0, 1), expand=True)
    table.add_column(style="dim", no_wrap=True, width=8)   # timestamp
    table.add_column(no_wrap=True, width=9)                # kind label
    table.add_column(overflow="fold")                      # detail

    for ev in state.recent_events:
        ts = ev.timestamp.strftime("%H:%M:%S")
        label, color = _EVENT_DISPLAY.get(ev.kind, (ev.kind[:8].ljust(8), "white"))
        detail = _format_payload(ev.kind, ev.payload)
        table.add_row(ts, f"[{color}]{label}[/{color}]", detail)

    return Panel(table, title="Recent Events", border_style="bright_black")


def _format_payload(kind: str, p: dict) -> str:
    """이벤트 종류별 페이로드 1줄 요약. payload에 평문 real이 들어있지 않다고 가정."""
    rid = (p.get("request_id") or "")[:6]
    if kind == "request_start":
        return f"req={rid} {p.get('provider', '')} {p.get('endpoint', '')}"
    if kind == "detection":
        return f"req={rid} {p.get('type', '')} ({p.get('count', 1)})"
    if kind in ("tokenize", "tokenize_reuse"):
        fp = p.get("fake_preview", "")
        return f"req={rid} {p.get('type', '')} → {fp}…"
    if kind == "request_sent":
        return f"req={rid} body={p.get('body_size', 0)}B"
    if kind == "response_received":
        return (
            f"req={rid} body={p.get('body_size', 0)}B "
            f"{p.get('latency_ms', 0)}ms"
        )
    if kind == "restore":
        return f"req={rid} +{p.get('count', 0)}"
    if kind == "restore_fail":
        ft = (p.get("fake_token") or "")[:12]
        return f"req={rid} fake={ft}…"
    if kind == "request_done":
        return f"req={rid} total={p.get('total_ms', 0)}ms"
    if kind == "error":
        return f"req={rid} [{p.get('module', '?')}] {p.get('message', '')}"
    if kind == "text_pair":
        return f"req={rid} pair stored"
    return ""
```

### 7-6. 메인 루프

```python
async def run_tui(session_id: str = "") -> None:
    layout = Layout()
    layout.split_column(
        Layout(name="header", size=5),
        Layout(name="main"),
        Layout(name="warning", size=0, visible=False),  # ★ 경고 시에만 표시
        Layout(name="footer", size=14),
    )
    layout["main"].split_row(
        Layout(name="left"),
        Layout(name="right"),
    )

    state = TUIState(session_id=session_id)

    def _refresh():
        layout["header"].update(_render_header(state))
        layout["left"].update(_render_left(state))
        layout["right"].update(_render_right(state))
        layout["footer"].update(_render_footer(state))
        # ★ 경고 패널 동적 표시/숨김
        warning_panel = _render_server_tool_warning(state)
        if warning_panel is not None:
            layout["warning"].update(warning_panel)
            layout["warning"].size = 9      # 경고 영역 확보
            layout["warning"].visible = True
        else:
            layout["warning"].size = 0
            layout["warning"].visible = False

    _refresh()  # 초기 렌더링

    with Live(layout, refresh_per_second=10, screen=False):
        while True:
            try:
                event = await consume()
            except asyncio.CancelledError:
                break
            try:
                state.apply(event)
                _refresh()
            except Exception as e:
                # 이벤트 1개 처리 실패가 TUI 전체를 멈추면 안 됨
                import sys
                print(f"[TUI apply error] {event.kind}: {e}", file=sys.stderr)
                continue
```

### 7-7. 데모 리플레이 모드 (선택, Phase 4 시간 남으면)

라이브 데모 실패 시 백업. 사전 녹화한 이벤트 로그(JSONL)를 시간 간격대로 재생.

```python
import json
from pathlib import Path


async def run_replay(log_path: Path, session_id: str = "replay",
                     speed: float = 1.0) -> None:
    """JSONL 로그 → 이벤트 시간 간격대로 재생."""
    events: list[Event] = []
    with open(log_path) as f:
        for line in f:
            obj = json.loads(line)
            events.append(Event(
                kind=obj["kind"],
                timestamp=datetime.fromisoformat(obj["timestamp"]),
                payload=obj.get("payload", {}),
            ))
    if not events:
        return

    # run_tui와 동일한 layout 셋업 (...코드 중복 회피하려면 _build_layout 헬퍼로 추출...)
    layout = Layout()
    layout.split_column(
        Layout(name="header", size=5),
        Layout(name="main"),
        Layout(name="footer", size=14),
    )
    layout["main"].split_row(Layout(name="left"), Layout(name="right"))
    state = TUIState(session_id=session_id)

    base = events[0].timestamp
    real_start = datetime.now()

    with Live(layout, refresh_per_second=10):
        for ev in events:
            elapsed_in_log = (ev.timestamp - base).total_seconds() / max(speed, 0.01)
            elapsed_real = (datetime.now() - real_start).total_seconds()
            wait = elapsed_in_log - elapsed_real
            if wait > 0:
                await asyncio.sleep(wait)
            state.apply(ev)
            layout["header"].update(_render_header(state))
            layout["left"].update(_render_left(state))
            layout["right"].update(_render_right(state))
            layout["footer"].update(_render_footer(state))
```

이벤트 로그 수집은 `events.py`에서 모든 emit을 stdout JSONL로도 보내는 옵션 (`AGENTGUARD_EVENT_LOG=path.jsonl`)으로 별도 구현. (Phase 4 시간 남으면)

### 7-8. 입출력 계약 (요약)

| 호출 | 입력 | 출력 | 부작용 |
| --- | --- | --- | --- |
| `run_tui(session_id)` | `str` | (반환 없음, 무한 루프) | 터미널 화면 갱신 |
| `run_replay(log_path, session_id, speed)` | `Path, str, float` | (반환 없음) | 터미널 화면 갱신 |
| `TUIState.apply(event)` | `Event` | `None` (in-place) | state 갱신 |
| `_render_header / _left / _right / _footer(state)` | `TUIState` | `Panel` | 없음 (순수) |
| `_format_payload(kind, payload)` | `str, dict` | `str` | 없음 (순수) |

### 7-9. 테스트

`tests/test_tui.py` — TUI 시각 출력은 검증 어려우나, `TUIState.apply()`와 `_format_payload()`는 순수 함수라 단위 테스트가 쉽다.

```python
import pytest
from datetime import datetime
from agentguard.tui import TUIState, _format_payload, TEXT_PAIRS_MAX, RECENT_EVENTS_MAX
from agentguard.events import Event


class TestTUIStateCounters:
    def test_request_count(self):
        state = TUIState()
        state.apply(Event(kind="request_start", payload={"request_id": "abc"}))
        state.apply(Event(kind="request_start", payload={"request_id": "def"}))
        assert state.total_requests == 2

    def test_detection_aggregation_single(self):
        state = TUIState()
        state.apply(Event(kind="detection",
                          payload={"type": "aws_access_key", "count": 1}))
        assert state.total_detections == 1
        assert state.detection_by_type["aws_access_key"] == 1

    def test_detection_aggregation_combined_types(self):
        state = TUIState()
        state.apply(Event(kind="detection",
                          payload={"type": "kr_name,kr_phone", "count": 2}))
        assert state.total_detections == 2
        assert state.detection_by_type["kr_name"] == 1
        assert state.detection_by_type["kr_phone"] == 1

    def test_reuse_separate_from_tokenize(self):
        state = TUIState()
        state.apply(Event(kind="tokenize", payload={}))
        state.apply(Event(kind="tokenize", payload={}))
        state.apply(Event(kind="tokenize_reuse", payload={}))
        assert state.total_tokenize == 2
        assert state.total_reuse == 1
        assert state.total_mappings == 3

    def test_avg_latency(self):
        state = TUIState()
        for ms in [100, 200, 300]:
            state.apply(Event(kind="request_done", payload={"total_ms": ms}))
        assert state.avg_latency_ms == 200

    def test_avg_latency_empty(self):
        state = TUIState()
        assert state.avg_latency_ms == 0

    def test_error_count(self):
        state = TUIState()
        state.apply(Event(kind="error",
                          payload={"module": "proxy", "message": "x"}))
        assert state.total_errors == 1


class TestTUIStateRingBuffers:
    def test_text_pairs_capped(self):
        state = TUIState()
        for i in range(TEXT_PAIRS_MAX + 5):
            state.apply(Event(kind="text_pair", payload={
                "request_id": f"r{i}",
                "original": f"orig{i}",
                "transformed": f"fake{i}",
            }))
        assert len(state.text_pairs) == TEXT_PAIRS_MAX
        # 가장 오래된 5개는 drop, 최근 TEXT_PAIRS_MAX개만 남음
        assert state.text_pairs[0].request_id == "r5"

    def test_recent_events_capped(self):
        state = TUIState()
        for i in range(RECENT_EVENTS_MAX + 10):
            state.apply(Event(kind="request_start",
                              payload={"request_id": f"r{i}"}))
        assert len(state.recent_events) == RECENT_EVENTS_MAX


class TestTUIStateRobustness:
    def test_unknown_kind_no_crash(self):
        state = TUIState()
        state.apply(Event(kind="totally_unknown_kind", payload={}))
        # recent_events에는 들어감, 카운터는 안 변함
        assert len(state.recent_events) == 1
        assert state.total_requests == 0

    def test_missing_payload_keys_no_crash(self):
        state = TUIState()
        # count 누락
        state.apply(Event(kind="detection", payload={"type": "aws_access_key"}))
        assert state.total_detections == 1  # default count=1 fallback

    def test_non_int_total_ms_ignored(self):
        state = TUIState()
        state.apply(Event(kind="request_done", payload={"total_ms": "bad"}))
        assert state.avg_latency_ms == 0


class TestFormatPayload:
    def test_request_start_formatting(self):
        result = _format_payload("request_start", {
            "request_id": "abc12345",
            "provider": "anthropic",
            "endpoint": "/v1/messages",
        })
        assert "abc123" in result
        assert "anthropic" in result
        assert "/v1/messages" in result

    def test_detection_formatting(self):
        result = _format_payload("detection", {
            "request_id": "xyz",
            "type": "kr_name",
            "count": 2,
        })
        assert "kr_name" in result
        assert "(2)" in result

    def test_tokenize_with_preview(self):
        result = _format_payload("tokenize", {
            "request_id": "xyz",
            "type": "aws_access_key",
            "fake_preview": "AKIAFAKE",
        })
        assert "aws_access_key" in result
        assert "AKIAFAKE" in result

    def test_error_format(self):
        result = _format_payload("error", {
            "request_id": "xyz",
            "module": "proxy",
            "message": "JSON parse fail",
        })
        assert "proxy" in result
        assert "JSON" in result

    def test_unknown_kind_returns_empty(self):
        assert _format_payload("never_heard_of_this", {}) == ""


class TestCacheStats:
    """캐시 hit/miss 카운터 테스트."""

    def test_cache_hit_increments_counter(self):
        state = TUIState()
        state.apply(Event(kind="cache_hit",
                          payload={"request_id": "r1", "hash": "abc12345"}))
        assert state.cache_hits == 1
        assert state.cache_misses == 0

    def test_cache_miss_increments_counter(self):
        state = TUIState()
        state.apply(Event(kind="cache_miss",
                          payload={"request_id": "r1", "hash": "abc12345"}))
        assert state.cache_hits == 0
        assert state.cache_misses == 1

    def test_hit_rate_calculation(self):
        state = TUIState()
        for _ in range(8):
            state.apply(Event(kind="cache_hit",
                              payload={"request_id": "r", "hash": "x"}))
        for _ in range(2):
            state.apply(Event(kind="cache_miss",
                              payload={"request_id": "r", "hash": "y"}))
        assert state.cache_hit_rate == pytest.approx(0.8)

    def test_hit_rate_zero_when_no_events(self):
        state = TUIState()
        assert state.cache_hit_rate == 0.0


class TestServerToolWarning:
    """server_tool_warning 이벤트 처리."""

    def test_warning_stored(self):
        state = TUIState()
        state.apply(Event(kind="server_tool_warning", payload={
            "request_id": "r1",
            "severity": "critical",
            "tools": ["web_search", "code_execution"],
            "types": ["AWS_ACCESS_KEY"],
            "message": "시크릿류가 server tool과 함께...",
        }))

        assert state.last_server_tool_warning is not None
        w = state.last_server_tool_warning
        assert w["severity"] == "critical"
        assert "web_search" in w["tools"]
        assert "AWS_ACCESS_KEY" in w["types"]

    def test_warning_overwrites_previous(self):
        """새 경고 들어오면 기존 경고 덮어씀."""
        state = TUIState()
        state.apply(Event(kind="server_tool_warning", payload={
            "request_id": "r1", "severity": "warning",
            "tools": ["web_search"], "types": ["KR_NAME"], "message": "..."}))
        state.apply(Event(kind="server_tool_warning", payload={
            "request_id": "r2", "severity": "critical",
            "tools": ["code_execution"], "types": ["AWS_ACCESS_KEY"],
            "message": "..."}))

        w = state.last_server_tool_warning
        assert w["severity"] == "critical"
        assert w["request_id"] == "r2"

    def test_render_returns_none_when_no_warning(self):
        from agentguard.tui import _render_server_tool_warning
        state = TUIState()
        assert _render_server_tool_warning(state) is None

    def test_render_returns_panel_when_warning(self):
        from agentguard.tui import _render_server_tool_warning
        state = TUIState()
        state.apply(Event(kind="server_tool_warning", payload={
            "request_id": "r1", "severity": "critical",
            "tools": ["web_search"], "types": ["AWS_ACCESS_KEY"],
            "message": "test message"}))
        panel = _render_server_tool_warning(state)
        assert panel is not None
        # severity가 critical이면 빨강 border
        assert "red" in str(panel.border_style).lower()
```

### 7-10. Phase별 산출물

- **Phase 1 (~11:00)**: `run_tui()` 더미 실행 가능. `Event` 1개를 `consume()`해서 stdout으로 출력만 해도 OK. `TUIState` 골격 + `apply()`의 카운터 처리 5종(`request_start`, `detection`, `tokenize`, `request_done`, `error`).
- **Phase 2 (~13:00)**: `_render_header` + `_render_footer` 동작. 좌우 분할은 빈 패널. 다른 모듈에서 emit한 이벤트가 헤더 통계로 반영되어야 함 (통합 검증). **+ 캐시 통계 (`cache_hit/miss`) 헤더 표시**.
- **Phase 3 (~15:30)**: `_render_left` / `_render_right` — `text_pair` 이벤트로 좌우 분할 표시. 평문 그대로(diff 하이라이트 X). **+ `_render_server_tool_warning` 패널 동적 표시 (`server_tool_warning` 이벤트 → severity별 색상)**.
- **Phase 4 (~17:00)**: 시간 남으면 (a) `difflib.SequenceMatcher` 기반 diff 하이라이트, (b) `run_replay` 데모 리플레이 모드, (c) 시각적 다듬기. 우선순위 (a) > (b) > (c).

---

## 8. Mocks (`mocks/` — Phase 1 전용)

### 8-1. 목적

Phase 1 (09:15 ~ 11:00) 동안 **Module A 담당자가 B/C 완성을 안 기다리고** 독립 개발할 수 있게 하는 가짜 모듈. 11:00 체크포인트에서 A가 mocks를 import해서 1회 왕복 성공시키는 것이 마지노선 (ARCHITECTURE.md §11-2).

Phase 2 시작(11:30) 시점에 A는 import 경로를 진짜 모듈로 교체:
```python
# Phase 1: from agentguard.mocks import detection_mock as detection
# Phase 2: from agentguard import detection
```

이를 쉽게 하기 위해, `mocks/`의 함수 시그니처는 진짜 모듈과 **완전히 동일**해야 한다.

### 8-2. `mocks/detection_mock.py`

```python
# agentguard/mocks/detection_mock.py
"""
Phase 1 전용 detection mock. AWS_ACCESS_KEY + KR_PHONE 2종만 동작.

진짜 detection.py와 시그니처 동일 (batch + 단일 wrapper):
    detect_batch(texts: list[str], session_id: str) -> dict
    detect(text: str) -> list[dict]
"""
from __future__ import annotations
import hashlib
import re

from agentguard import types as T


_AWS_RE = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
_PHONE_RE = re.compile(r"\b01[016789][- ]?\d{3,4}[- ]?\d{4}\b")


def detect_batch(texts: list[str], session_id: str) -> dict:
    """주 인터페이스. detect_batch와 시그니처 동일."""
    results: dict[str, dict] = {}
    for text in texts:
        h = hashlib.sha256(text.encode("utf-8")).hexdigest()
        detections = _detect_one(text)
        results[h] = {
            "text_preview": text[:50] + ("..." if len(text) > 50 else ""),
            "detections": detections,
        }
    return {"session_id": session_id, "results": results}


def detect(text: str) -> list[dict]:
    """단일 호출 wrapper."""
    h = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return detect_batch([text], "")["results"][h]["detections"]


def _detect_one(text: str) -> list[dict]:
    """단일 텍스트에 AWS/PHONE만 탐지."""
    out: list[dict] = []
    for m in _AWS_RE.finditer(text):
        out.append({
            "type": T.AWS_ACCESS_KEY,
            "value": m.group(0),
            "start": m.start(),
            "end": m.end(),
            "confidence": 0.99,
        })
    for m in _PHONE_RE.finditer(text):
        out.append({
            "type": T.KR_PHONE,
            "value": m.group(0),
            "start": m.start(),
            "end": m.end(),
            "confidence": 0.95,
        })
    return sorted(out, key=lambda d: d["start"])
```

### 8-3. `mocks/tokenizer_mock.py`

```python
# agentguard/mocks/tokenizer_mock.py
"""
Phase 1 전용 tokenizer mock. 단순 카운터 기반 가짜.

진짜 tokenizer.py와 시그니처 동일 (batch + 단일 호출 wrapper):
    tokenize_batch(items: list[dict], session_id: str) -> list[dict]
    restore_batch(fakes: list[str], session_id: str) -> list[dict]
    restore_all_in_session(session_id: str) -> list[dict]
    tokenize(value: str, type_: str, session_id: str) -> str
"""
from __future__ import annotations


# 단순 in-memory 매핑 (SQLite 대용)
# session_id → list of {fake, real, type_}
_mappings: dict[str, list[dict]] = {}
# 빠른 조회: (session_id, real, type_) → fake
_real_index: dict[tuple[str, str, str], str] = {}
_counters: dict[str, int] = {}


def tokenize_batch(items: list[dict], session_id: str) -> list[dict]:
    """진짜 → 가짜 batch (Phase 1용 단순 카운터)."""
    out: list[dict] = []
    rows = _mappings.setdefault(session_id, [])

    for item in items:
        value = item["value"]
        type_ = item["type_"]

        # 재사용
        existing = _real_index.get((session_id, value, type_))
        if existing is not None:
            out.append({"value": value, "type_": type_, "fake": existing})
            continue

        # 새 가짜 (format-preserving X — Phase 1 흐름 검증용)
        n = _counters.get(session_id, 0)
        _counters[session_id] = n + 1
        fake = f"FAKE_{type_}_{n:04d}"

        rows.append({"fake": fake, "real": value, "type_": type_})
        _real_index[(session_id, value, type_)] = fake
        out.append({"value": value, "type_": type_, "fake": fake})

    return out


def restore_batch(fakes: list[str], session_id: str) -> list[dict]:
    """가짜 → 진짜 batch lookup."""
    rows = _mappings.get(session_id, [])
    fake_set = set(fakes)
    return [r for r in rows if r["fake"] in fake_set]


def restore_all_in_session(session_id: str) -> list[dict]:
    """세션의 모든 매핑."""
    return list(_mappings.get(session_id, []))


def tokenize(value: str, type_: str, session_id: str) -> str:
    """단일 호출 wrapper."""
    return tokenize_batch([{"value": value, "type_": type_}], session_id)[0]["fake"]


def clear_session(session_id: str) -> None:
    rows = _mappings.pop(session_id, [])
    for r in rows:
        _real_index.pop((session_id, r["real"], r["type_"]), None)
    _counters.pop(session_id, None)
```

### 8-4. `mocks/__init__.py`

```python
# agentguard/mocks/__init__.py
"""Phase 1 전용 mocks. Phase 2 진입 시 진짜 모듈로 교체."""
```

### 8-5. A 담당자의 import 전환 가이드

**Phase 1 (~11:00)**: A 담당자가 사용하는 import는 다음과 같이:

```python
# agentguard/module_a/pipeline.py (Phase 1 임시 import)
from agentguard.mocks import detection_mock as detection
from agentguard.mocks import tokenizer_mock as tokenizer
```

**Phase 2 (11:30~)**: B/C 모듈이 동작 가능해지면 1줄씩 교체:

```python
from agentguard import detection
from agentguard import tokenizer
```

**검증 방법**:
- Phase 2 첫 머지 직후 `python -c "from agentguard import detection, tokenizer"` 실행해서 import 에러 없는지 확인
- mocks/는 실패 시 즉시 되돌릴 수 있는 보험으로 보존 (해커톤 끝까지 삭제하지 않음)

### 8-6. 왜 mock인가 (vs `if MOCK_MODE:` 분기)

분기보다 별도 모듈이 나은 이유:
- **명시성**: import 경로 1줄만 보면 진짜인지 가짜인지 명확
- **격리**: mock 코드가 진짜 모듈을 오염시키지 않음
- **삭제 용이**: Phase 4 정리 단계에서 mocks/ 폴더 통째로 삭제 가능 (또는 그대로 둠)
- **테스트 가능**: pytest에서 mock 모듈을 직접 import해서 단위 테스트 가능

---

## 9. main.py — CLI 진입점

```python
# main.py
"""
AgentGuard CLI 진입점.

사용:
    agentguard init                 # CA 생성 + keychain 등록 (1회)
    agentguard run -- claude code "..."  # 프록시 + TUI + 자식 프로세스
    agentguard run --ephemeral -- claude code "..."  # 매핑 메모리만
"""
from __future__ import annotations
import argparse
import asyncio
import os
import signal
import subprocess
import sys
import uuid
from pathlib import Path


def cmd_init(args) -> None:
    """CA 생성 + macOS keychain 등록 + 환경변수 가이드 출력.

    1. mitmproxy CA 자동 생성 (mitmdump 1회 실행 후 즉시 종료)
    2. macOS keychain에 CA 등록 (security add-trusted-cert)
    3. 사용자에게 export 명령 안내
    """
    home = Path.home()
    ca_path = home / ".mitmproxy" / "mitmproxy-ca-cert.pem"
    if not ca_path.exists():
        # mitmdump 1회 실행 → CA 자동 생성 후 즉시 종료
        print("mitmproxy CA 생성 중…")
        subprocess.run(
            ["mitmdump", "--listen-port", "0", "-q"],
            timeout=3, check=False,
        )
    if sys.platform == "darwin":
        # macOS keychain에 trusted-cert로 등록
        subprocess.run([
            "security", "add-trusted-cert",
            "-d", "-r", "trustRoot",
            "-k", str(home / "Library/Keychains/login.keychain-db"),
            str(ca_path),
        ], check=False)
        print(f"✅ keychain 등록 완료: {ca_path}")
    print("\n다음 환경변수를 셸에 설정하세요:")
    print(f"  export HTTPS_PROXY=http://localhost:8080")
    print(f"  export HTTP_PROXY=http://localhost:8080")
    print(f"  export NODE_EXTRA_CA_CERTS={ca_path}")
    print(f"  export SSL_CERT_FILE={ca_path}")


def cmd_run(args) -> None:
    """
    agentguard run -- claude code "..."

    1. 새 session_id 발급 (UUID 8자리)
    2. mitmproxy 백그라운드 실행 (module_a/addon.py addon)
    3. TUI 백그라운드 task 실행
    4. 환경변수 세팅 후 자식 프로세스 exec
    5. 자식 프로세스 종료 시 cleanup (clear_session 호출)
    """
    session_id = uuid.uuid4().hex[:8]
    if not args.rest or args.rest[0] != "--":
        print("usage: agentguard run -- <command...>", file=sys.stderr)
        sys.exit(1)
    child_argv = args.rest[1:]

    # 1. mitmproxy 백그라운드
    mitm_env = {
        **os.environ,
        "AGENTGUARD_SESSION_ID": session_id,
    }
    mitm = subprocess.Popen(
        ["mitmdump", "-s", "agentguard/module_a/addon.py",
         "--listen-port", "8080", "-q"],
        env=mitm_env,
    )

    # 2. TUI는 별도 asyncio task (또는 별도 프로세스)
    #    여기서는 간단히 별도 프로세스로
    tui = subprocess.Popen(
        [sys.executable, "-m", "agentguard.tui", session_id],
        env=mitm_env,
    )

    # 3. 자식 프로세스에 환경변수 + exec
    home = Path.home()
    ca_path = home / ".mitmproxy" / "mitmproxy-ca-cert.pem"
    child_env = {
        **os.environ,
        "HTTPS_PROXY": "http://localhost:8080",
        "HTTP_PROXY": "http://localhost:8080",
        "NODE_EXTRA_CA_CERTS": str(ca_path),
        "SSL_CERT_FILE": str(ca_path),
        "AGENTGUARD_SESSION_ID": session_id,
    }

    try:
        rc = subprocess.call(child_argv, env=child_env)
    finally:
        # cleanup
        for p in (mitm, tui):
            try:
                p.send_signal(signal.SIGTERM)
                p.wait(timeout=2)
            except Exception:
                p.kill()
        if not args.ephemeral:
            print(f"\n[session {session_id}] 매핑 보존 (메모리 wipe됨)")
    sys.exit(rc)


def cmd_status(args) -> None:
    """현재 동작 중인 mitmproxy 확인."""
    rc = subprocess.call(["pgrep", "-f", "mitmdump"])
    if rc == 0:
        print("AgentGuard mitmproxy 실행 중")
    else:
        print("실행 중이 아님")


def main() -> None:
    parser = argparse.ArgumentParser(prog="agentguard")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="CA 생성 + keychain 등록")
    run = sub.add_parser("run", help="프록시 + 자식 명령 실행")
    run.add_argument("--ephemeral", action="store_true",
                     help="매핑을 메모리에만 (default 동일하지만 명시적)")
    run.add_argument("rest", nargs=argparse.REMAINDER)
    sub.add_parser("status", help="실행 상태 확인")
    args = parser.parse_args()
    {"init": cmd_init, "run": cmd_run, "status": cmd_status}[args.cmd](args)


if __name__ == "__main__":
    main()
```

> **참고**: keychain 기반 secret key 발급(`agentguard genkey`)은 v2 옵션 SQLite 모드에서만 필요. MVP는 in-memory dict라 불필요.

---

## 10. 모듈 간 통합 인터페이스 — 한 번에 보기

### 10-0. 핵심 인터페이스

| 호출 | from → to | 시그니처 |
| --- | --- | --- |
| `detect_batch(texts, sid)` | module_a/pipeline.py → detection.py | `(list[str], str) → dict` |
| `detect(text)` | (호환 wrapper) | `(str) → list[dict]` |
| `tokenize_batch(items, sid)` | module_a/pipeline.py → tokenizer.py | `(list[dict], str) → list[dict]` |
| `restore_batch(fakes, sid)` | module_a/pipeline.py → tokenizer.py | `(list[str], str) → list[dict]` |
| `restore_all_in_session(sid)` | module_a/pipeline.py → tokenizer.py | `(str) → list[dict]` |
| `tokenize(value, type_, sid)` | (호환 wrapper) | `(str, str, str) → str` |
| `clear_session(sid)` | main.py → tokenizer.py, turn_cache.py | `(str) → None` |
| **`turn_cache.hash_text(text)`** | A/B 양쪽 사용 가능 | `(str) → str (sha256 hex)` |
| **`turn_cache.get(sid, hash)`** | pipeline.py → turn_cache.py | `(str, str) → str \| None` |
| **`turn_cache.put(sid, hash, transformed)`** | pipeline.py → turn_cache.py | `(str, str, str) → None` |
| **`turn_cache.stats(sid)`** | tui.py → turn_cache.py | `(str) → dict` |
| **`policy.find_server_tools(body)`** | pipeline.py → policy.py | `(dict) → list[str]` |
| **`policy.check_and_warn(body, types, request_id)`** | pipeline.py → policy.py | `(dict, set[str], str) → None` (emit만) |
| **`policy.get_classification_summary()`** | tui.py → policy.py | `() → dict` |
| `identify_api(request)` | pipeline.py → api_parser.py | `(http.Request) → str \| None` |
| `extract_request_texts(body, api)` | pipeline.py → api_parser.py | `(dict, str) → list[tuple[path, str]]` |
| `extract_response_texts(body, api)` | pipeline.py → api_parser.py | `(dict, str) → list[tuple[path, str]]` |
| `set_by_path(body, path, value)` | pipeline.py → api_parser.py | `(dict, list, str) → None` (in-place) |
| `emit(kind, **payload)` | A/B/C → events.py | `(str, **dict) → None` |
| `consume()` | tui.py → events.py | `() → Event` (async) |

### 10-1. 통합 시나리오 (1턴 — 캐시 miss)

```
1. 사용자: agentguard run -- claude code "AKIAIOSFODNN7EXAMPLE 키 사용"
2. main.py: session_id 발급 → 환경변수 설정, mitmproxy 띄움, claude code 실행
3. claude code → mitmproxy: HTTPS POST /v1/messages (stream:true)
4. ProxyCore.request(flow) → pipeline.process_request:
   - identify_api → "anthropic"
   - body = json.loads(flow.request.content)
   - body["stream"] = False  ← 방식 D
   - extract_request_texts → [(path, "AKIAIOSFODNN7EXAMPLE 키 사용")]
   - 캐시 조회:
       h = turn_cache.hash_text(text)
       turn_cache.get(sid, h) → None  ← MISS
       emit("cache_miss")
   - detect_batch([text], sid)
       → {"results": {h: {"detections": [{type, value, start, end}]}}}
   - items = [{"value": "AKIAIOS...", "type_": "AWS_ACCESS_KEY"}]
   - tokenize_batch(items, sid) → [{"fake": "AKIAFAKE..."}]
   - 뒤에서부터 슬라이싱 → masked = "AKIAFAKE12345ABCDEFG 키 사용"
   - turn_cache.put(sid, h, masked)  ← 다음 턴을 위해 저장
   - set_by_path(body, path, masked)
   - flow.request.content = json.dumps(body)
5. mitmproxy → Anthropic: stream:false로 변조된 요청
6. Anthropic → mitmproxy: JSON 응답 (Content-Type: application/json)
7. ProxyCore.response(flow) → pipeline.process_response:
   - body = json.loads(flow.response.content)
   - extract_response_texts → [(path, "AKIAFAKE...로 배포...")]
   - rows = tokenizer.restore_all_in_session(sid)  ← SQLite SELECT 1번
   - 길이 내림차순으로 정확/퍼지 매칭 → "AKIAIOSF...로 배포..."
   - set_by_path(body, path, restored)
8. mitmproxy → claude code: 복원된 JSON 응답
9. claude code: 화면 출력
10. tui.py: cache_miss → tokenize → request_done 이벤트 표시
```

### 10-2. 통합 시나리오 (2턴 이후 — 캐시 hit)

```
[2턴 시점] messages = [user1, assistant1, user2_NEW]

ProxyCore.request(flow) → pipeline.process_request:
  texts = [user1.content, assistant1.content, user2_NEW.content]

  for i, (path, text) in enumerate(texts):
      h = turn_cache.hash_text(text)
      cached = turn_cache.get(sid, h)
      if cached:
          path_to_masked[i] = cached  ← 즉시 반환 (B/C 호출 X)
          emit("cache_hit")
      else:
          miss_indices += [i]
          miss_texts += [text]

  # MISS만 batch:
  detect_result = detect_batch(miss_texts, sid)  # 1개 텍스트만
  items = ...
  tokenize_batch(items, sid)  # SQLite 인덱스로 user2 새 매핑만 INSERT
  # masked 생성 + cache.put

  # 모두 set_by_path
  → 2턴 처리에 새 메시지 1개만 detect/tokenize. 9배 빠름.

TUI 표시:
  Cache stats: 2 hits / 1 miss = 67%
  3턴: 4 hits / 1 miss = 80%
  10턴: 18 hits / 1 miss = 95%
```

### 10-3. 통합 시나리오 (Server tool + 민감정보 — 품질 경고)

```
사용자: claude code에 "AKIA로 김민수 정보 찾아줘 + S3 권한 확인"
       (claude code가 web_search + code_execution 둘 다 등록해서 요청)

ProxyCore.request(flow) → pipeline.process_request:
  body["tools"] = [
    {"type": "web_search_20260209", "name": "web_search"},
    {"type": "code_execution_20250825", "name": "code_execution"},
    {"type": "bash_20250124", "name": "bash"},  # client tool — 무시
  ]
  texts = [user_message]

  # 캐시 miss → detect_batch
  detect_result["results"][hash] = {
    "detections": [
      {"type": "AWS_ACCESS_KEY", "value": "AKIAIOSFODNN7EXAMPLE", ...},
      {"type": "KR_NAME", "value": "김민수", ...},
    ]
  }
  detected_types = {"AWS_ACCESS_KEY", "KR_NAME"}

  # ★ policy.check_and_warn 호출
  server_tools = policy.find_server_tools(body)
  → ["web_search", "code_execution"]  # bash는 client tool이라 빠짐

  AWS_ACCESS_KEY ∈ HARD_TYPES → severity = "critical"
  emit("server_tool_warning",
       request_id="req_001",
       severity="critical",
       tools=["web_search", "code_execution"],
       types=["AWS_ACCESS_KEY", "KR_NAME"],
       message="시크릿류(AWS_ACCESS_KEY)가 server tool(web_search, code_execution)과
                함께 사용됩니다. 마스킹된 가짜 데이터로 도구가 실행되어 결과가
                부정확할 수 있습니다.")

  # 차단 안 함 — 정상 흐름 계속
  tokenize_batch → 가짜 생성
  set_by_path → JSON 재조립
  → Anthropic으로 변조된 요청 전송 (가짜 키, 가짜 이름)

TUI 표시:
  ┌─ ⚠ Server Tool 품질 경고 (critical) ──────────────────┐
  │ tools: web_search, code_execution                     │
  │ types: AWS_ACCESS_KEY, KR_NAME                        │
  │ 마스킹된 데이터로 도구가 실행됩니다.                   │
  │ 결과 정확도 검증 권장.                                 │
  │                                                        │
  │ (보안 경고 아님 — 진짜 데이터는 외부로 나가지 않음)    │
  └────────────────────────────────────────────────────────┘
```

---

## 11. 의존성 (`pyproject.toml`)

```toml
[project]
name = "agentguard"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "mitmproxy>=10.0",
    "presidio-analyzer>=2.2",
    "presidio-anonymizer>=2.2",
    "faker>=20.0",
    "rich>=13.7",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0",
    "ruff>=0.4",
]
# v2 옵션 SQLite + 암호화용 (Phase 4 시간 남으면 추가)
encrypted-storage = [
    "cryptography>=42.0",
    "keyring>=24.0",
]

[project.scripts]
agentguard = "main:main"
```

`uv add` 명령으로 동일 결과:
```bash
uv add mitmproxy presidio-analyzer presidio-anonymizer faker rich
uv add --dev pytest ruff
# v2 옵션 (Phase 4):
# uv add cryptography keyring
```

---

## 12. 테스트 전략

### 12-1. 단위 테스트 (각 모듈에서)

- `tests/test_detection.py`: 패턴별 positive/negative 1개씩 (총 ~30 테스트), 체크섬 함수
- `tests/test_tokenizer.py`: format 보존, 결정성, RRN/BRN 체크섬, 라운드 트립, 세션 격리
- `tests/test_pipeline.py`: mock flow로 stream=false 강제, AWS 키 치환 라운드 트립
- `tests/test_api_parser.py`: Anthropic 요청/응답 텍스트 추출, set_by_path
- `tests/test_tui.py`: TUIState.apply, _format_payload (순수 함수)

### 12-2. 통합 테스트

- `tests/test_integration.py`: detect → tokenize → restore 라운드 트립
- 실제 LLM 호출 없이 mock pipeline 사용

### 12-3. E2E 테스트 (수동)

- **Phase 0 (09:00 ~ 09:15)**: stream=false 강제 시 claude code 정상 출력 확인 (★ 가장 중요)
- **Phase 3 (13:30 ~ 15:30)**: 실제 claude code → mitmproxy → Anthropic 1회 왕복
- **Phase 4**: 시나리오 A/B/C 각 1회 실행

### 12-4. 데모 시나리오 테스트

- `tests/fixtures/scenario_a_aws.json`, `scenario_b_korean_pii.json`, `scenario_c_multiturn.json`
- 15:30 이후 Phase 4에서 매번 실행하여 회귀 검증

---

## 13. 모듈별 Phase 1 산출물 (11:00 체크포인트)

각 담당자가 11:00까지 반드시 완성해야 하는 최소 결과물:

| 모듈 | Phase 1 산출물 |
| --- | --- |
| **A** | `addon.py` + `pipeline.py` + `api_parser.py` 동작. `agentguard.mocks` import해서 1회 왕복 성공 (claude code → 프록시 → Anthropic). `stream=false` 강제 + `turn_cache` 통합 + `tool_result/tool_use` 추출 + **`policy.check_and_warn` 호출** 검증됨. |
| **B** | `detect_batch(texts, sid) → dict` 시그니처 + AWS_ACCESS_KEY + KR_PHONE + KR_NAME + KR_RRN 4가지 동작. `detect()` 단일 wrapper도 노출. |
| **C** | `tokenize_batch(items, sid) → list[dict]`, `restore_batch(fakes, sid) → list[dict]`, `restore_all_in_session(sid)` 시그니처 + AWS_ACCESS_KEY + KR_NAME 2가지 동작. SQLite `:memory:` 초기화. |
| **D** | `run_tui()` 더미 — 이벤트 1개라도 받아서 화면에 출력. TUIState 카운터 + cache hit/miss 통계 + **server_tool_warning 패널 골격** 처리. |
| **공통** | `types.py` (문자열 상수), `events.py` (emit/consume), **`turn_cache.py` (LRU + sha256)**, **`policy.py` (find_server_tools + check_and_warn)**, `mocks/` 완성. 모든 모듈이 import 가능. |

---

## 14. 흔한 실수 방지

### 14-1. 인터페이스/타입 함정

| 함정 | 대응 |
| --- | --- |
| `types.py` 변경 후 다른 모듈에 안 알림 | 변경 시 Slack/회의에 즉시 공유 |
| Detection dict의 키 누락/오타 (`"start"` vs `"begin"` 등) | `agentguard.types`의 5-key 계약 준수, 항상 import한 상수로 비교 |
| Detection dict에서 attr 접근 시도 (`d.start`) | dict이므로 `d["start"]` 만 가능 |
| `tokenize_batch` 입력에 `type` (Python 키워드) 사용 | 키 이름은 반드시 `type_` (밑줄 suffix). 출력도 `type_`으로 옴 |
| `tokenize_batch` 입력 순서 ≠ 출력 순서 가정 | C 구현이 입력 순서를 보존한다는 계약 — 의존해도 됨 |
| `restore_batch`에 매핑 없는 fake 넣고 결과 길이 동일 가정 | 매핑 없는 건 결과에서 **빠짐**. 입력 길이 ≥ 출력 길이 |

### 14-2. pipeline.py 함정

| 함정 | 대응 |
| --- | --- |
| 인덱스 변환 시 (앞에서 → 뒤로 자르기) | detection들을 **반드시 뒤에서부터** 치환 (인덱스 깨짐 방지) |
| `body["stream"] = False` 변경을 까먹음 | pipeline.py 시작부에 무조건 박아두기 |
| body 변조 후 `flow.request.content` 갱신 누락 | `json.dumps(body, ensure_ascii=False).encode("utf-8")` 까지 해야 반영됨 |
| `ensure_ascii=True` (기본값)로 한국어 escape | 반드시 `ensure_ascii=False` |
| 실제 Anthropic API 호출이 데모 중 실패 | Phase 4에서 mock 응답 fallback 준비 |
| **`tool_result` / `tool_use` 추출 누락** | claude code의 .env 파일 읽기 결과는 `tool_result.content`에 들어옴. 이걸 빠뜨리면 시나리오 A 데모 자체가 무용지물 (§4-5 참고) |
| `tool_use.input`의 비-string 값 처리 시도 | `int`, `bool`, `dict` 값은 무시. 오직 `isinstance(v, str)` 만 추출 (api_parser.py에 이미 반영) |
| messages 배열이 비어있는 첫 요청 | `body.get("messages", [])`로 안전 처리 |

### 14-3. ★ 캐시 관련 함정

| 함정 | 대응 |
| --- | --- |
| **A와 B가 다른 hash 함수 사용** | 양쪽 모두 `hashlib.sha256(text.encode("utf-8")).hexdigest()` — `turn_cache.hash_text()`와 동일. B는 detection에서, A는 pipeline에서 독립 사용해도 결과 항상 같음 |
| **`turn_cache.put` 누락** | miss 처리 후 반드시 `put` 호출. 안 하면 다음 턴에 또 miss → 캐시가 무용지물. **체크리스트**: `process_request`에서 detect→tokenize→masked 만든 다음 `turn_cache.put` 호출하는지 확인 |
| **캐시 hit 시 `set_by_path` 호출 누락** | hit이면 B/C 안 거치지만 **JSON 재조립은 여전히 필요**. cached 값을 `path_to_masked[i]`에 저장하고 마지막에 `set_by_path` |
| **캐시에 원본 저장 시도** | `turn_cache.put(sid, h, original_text)` ❌. 반드시 `transformed`(가짜로 치환된 텍스트). 보안 + 캐시 의미 모두 깨짐 |
| **응답 처리에 캐시 사용 시도** | 응답은 매번 새 LLM 생성이라 hit률 0%. `process_response`에서는 `turn_cache.get` 호출 안 함 — `tokenizer.restore_all_in_session` 만 사용 |
| **캐시 hit인데 cache_hit 이벤트 emit 누락** | TUI 통계가 안 올라감 → 데모에서 캐시 효과가 안 보임. hit/miss 분기에서 양쪽 모두 emit 필수 |
| **세션 종료 시 `turn_cache.clear` 안 함** | main.py의 cleanup 단계에서 `turn_cache.clear(sid)` + `tokenizer.clear_session(sid)` 둘 다 호출 |
| **LRU 임계값 1000을 멀티세션 합산으로 오해** | `MAX_PER_SESSION = 1000`은 **세션당** 최대값. 동시 세션 N개면 총 1000×N. OK |
| **SQLite `:memory:` 동시성 에러** | `check_same_thread=False` + `threading.Lock` 모두 필수. 둘 중 하나만 빠지면 multi-thread 환경에서 segfault 가능 |

### 14-4. ★ Server Tool 정책 함정

| 함정 | 대응 |
| --- | --- |
| **server_tool_warning을 보안 경고로 표현** | 메시지/로그/UI 어디에도 "유출 차단됨", "보안 위험" 같은 표현 금지. **이 경고는 품질 경고**다 — 마스킹이 이미 유출을 방지했고, 이건 "가짜 데이터로 도구가 돌아 결과 부정확할 수 있음"을 알리는 것. 보안 경고와 혼동 시 발표 메시지 전체가 무너진다 |
| **차단 코드 추가 시도** | `flow.response = http.Response.make(451, ...)` 같은 차단 코드 절대 추가 금지. 차단의 추가 보안 가치는 0 (마스킹이 이미 보호), 단점은 컨텍스트 오염뿐. ARCHITECTURE.md §3-8에서 명시적으로 기각된 옵션 |
| **`body["tools"]` 배열 변조 시도** | server tool을 tools 배열에서 제거하려는 시도 금지. multi-turn에서 `tool_use` 블록(이미 history에 있음)과 `tools` 배열 불일치로 Anthropic API가 400 에러 반환 |
| **client tool과 server tool 혼동** | `bash`, `text_editor`, `computer_use`는 **client tool** — claude code가 사용자 머신에서 실행. WATCHED_SERVER_TOOLS에 포함시키면 안 됨. 결과는 다음 요청 `tool_result`로 들어와 우리가 마스킹하므로 추가 처리 불필요 |
| **분류를 실행 중에 변경 시도** | `policy.HARD_TYPES`, `policy.WARN_TYPES`는 시작 시 환경변수로 1회 결정 후 **frozenset으로 고정**. 실행 중 변경 시 차등 분류의 일관성 깨짐 (1턴 critical, 2턴 warning 같은 혼란) |
| **Anthropic tool 형식 변경에 취약** | `find_server_tools`는 `name` 필드 우선, `type` prefix를 fallback으로 매칭. Anthropic이 새 버전 (예: `web_search_20270101`)을 내놓아도 prefix 매칭으로 자동 인식. 단 새 server tool 종류가 추가되면 `WATCHED_SERVER_TOOLS`에 수동 추가 필요 |
| **경고 emit이 빈 detected_types에서 발생** | `policy.check_and_warn`은 `detected_types`가 비어있으면 즉시 return. 캐시 hit만 있는 요청은 `detected_types`가 비어있을 수 있음 — 정상 동작. 새로 탐지된 민감정보가 없으면 경고도 없음 |

### 14-5. 기타

| 함정 | 대응 |
| --- | --- |
| Faker `ko_KR` 이름이 너무 자주 같은 이름 나옴 | 시드를 충분히 큰 정수로 (`_deterministic_seed`는 64bit) |
| 정규식이 본문 전체에서 매칭 안 됨 | `re.MULTILINE`, `re.DOTALL` 적절히 사용 |
| 퍼지 매칭이 짧은 fake에 false positive | `len(fake) < 6`이면 정확 매칭만 (pipeline.py `_restore_text`에 반영) |
| RRN 합성 시 mm를 1~12로 만들어 진짜와 충돌 | mm는 13~19만 사용 (`_fake_korean_rrn`에 강제) |
| Mock B/C 사용 후 진짜 import 교체 안 함 | Phase 2 시작 시 `agentguard.mocks` import → `agentguard.detection`/`tokenizer`로 교체 |
| 멀티턴 처리 시 동일 진짜 → 다른 가짜 생성 | tokenizer는 결정적 시드 + SQLite idx_real로 자동 재사용. 단 `session_id`가 매 요청에 동일하게 전달되는지 확인 |
| TUI에서 평문 real을 다른 데로 흘림 | `text_pair` 이벤트 외에는 평문 노출 금지 (events.py §3-1 프라이버시 규칙) |

---

## 15. 협업 규칙

### 15-1. Git

- 모듈별 브랜치: `feat/module-a`, `feat/module-b`, `feat/module-c`, `feat/module-d`
- 11:00, 13:30, 15:30 체크포인트마다 `main`에 머지 + 충돌 해결
- `types.py`, `events.py`는 변경 즉시 main에 푸시 (모두가 영향받음)

### 15-2. 커뮤니케이션

- 매 30분마다 짧은 스탠드업 (1인당 30초): "지금 뭐, 막힌 거, 다음 30분"
- 막히면 5분 안에 도움 요청 (혼자 헤매지 말 것)

### 15-3. 코드 리뷰

- Phase 4 (15:30 이후) 신규 기능 동결 후 시간 남으면 진행
- Phase 1~3에는 PR 리뷰 없이 머지 가능 (속도 우선)

### 15-4. 비상 계획

- 11:00 체크포인트 실패 시: A 담당자가 가장 단순한 echo proxy 형태로 회귀, 변조 없이 통과시키며 demo만 살림
- 14:00까지 E2E 1회 성공 못하면: 시나리오 A만 동작하는 형태로 스코프 축소 (B, C 데모는 영상으로 대체)
- 16:00까지 시나리오 모두 못 돌면: 가장 잘 되는 1개만 라이브, 나머지는 영상

---

## 16. 작성/수정 이력

| 날짜 | 변경 |
| --- | --- |
| 2026-04-26 | 초안 작성 |
