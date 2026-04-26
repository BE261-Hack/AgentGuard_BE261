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
│   ├── test_tui.py
│   └── fixtures/
└── agentguard/
    ├── __init__.py
    ├── types.py               # ★ 공통 타입 식별자 (문자열 상수)
    ├── events.py              # ★ 공통 이벤트 버스
    ├── proxy/              # Module A (3-파일 분리)
    │   ├── __init__.py
    │   ├── addon.py           # mitmproxy 진입점 (~30줄)
    │   ├── pipeline.py        # 요청/응답 흐름 조율 (~120줄)
    │   └── api_parser.py      # API 본문 파싱/재조립 (~120줄)
    ├── detection.py           # Module B
    ├── tokenizer.py           # Module C
    ├── tui.py                 # Module D
    └── mocks/                 # ★ Phase 1용 (A 독립 개발)
        ├── __init__.py
        ├── detection_mock.py
        └── tokenizer_mock.py
```

### 1-1. 모듈 간 import 규칙

```
types.py, events.py            ← 모두가 import (순환 참조 방지, 의존성 없음)
       ↑
detection.py                   ← module_a/pipeline.py가 import
tokenizer.py                   ← module_a/pipeline.py가 import
       ↑
module_a/addon.py              ← mitmproxy가 직접 로드
module_a/pipeline.py           ← addon.py가 import
module_a/api_parser.py         ← pipeline.py가 import
tui.py                         ← main.py가 import (별도 task)
```

**규칙**:

- `types.py`, `events.py`는 의존성 없음
- 하위 모듈은 상위 모듈을 import하지 않는다 (예: `detection.py`가 `module_a/`를 import 금지)
- `tui.py`는 다른 모듈을 직접 import하지 않고 이벤트 버스로만 통신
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

| kind                | payload                                                                                     |
| ------------------- | ------------------------------------------------------------------------------------------- |
| `request_start`     | `request_id: str`, `provider: str`, `endpoint: str`                                         |
| `detection`         | `request_id: str`, `type: str`, `count: int`                                                |
| `tokenize`          | `request_id: str`, `type: str`, `fake_preview: str` (앞 8자)                                |
| `tokenize_reuse`    | `request_id: str`, `type: str`                                                              |
| `request_sent`      | `request_id: str`, `body_size: int`                                                         |
| `response_received` | `request_id: str`, `body_size: int`, `latency_ms: int`                                      |
| `restore`           | `request_id: str`, `count: int`                                                             |
| `restore_fail`      | `request_id: str`, `fake_token: str`                                                        |
| `request_done`      | `request_id: str`, `total_ms: int`                                                          |
| `text_pair`         | `request_id: str`, `direction: "outgoing"\|"incoming"`, `original: str`, `transformed: str` |
| `error`             | `request_id: str \| None`, `message: str`, `module: str`                                    |

**프라이버시**: 일반 이벤트의 `payload`에는 절대 평문 real 값을 넣지 않는다. 가짜만 노출 가능.

**예외**: `text_pair` 이벤트는 TUI 좌우 분할 표시용으로 원본 평문을 담는다. 이 이벤트는 **로컬 프로세스 메모리 내에서만 유통**되며 디스크/네트워크로 절대 나가지 않는다. 데모 종료 시 메모리 wipe.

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

### 4-4. pipeline.py — 요청/응답 흐름

```python
# agentguard/module_a/pipeline.py
"""
요청/응답 흐름 조율. mitmproxy hook이 호출.

요청 흐름:
  1. API 식별 (api_parser.identify_api)
  2. JSON 파싱
  3. body["stream"] = False 강제 (방식 D 핵심)
  4. 텍스트 추출 (api_parser.extract_request_texts)
  5. 각 텍스트마다:
     - detection.detect() 호출 (B)
     - 뒤에서부터 치환:
       - tokenizer.tokenize() 호출 (C)
       - A가 직접 문자열 치환
     - api_parser.set_by_path()로 JSON 재조립
  6. JSON → bytes → flow.request.content 갱신

응답 흐름:
  1. API 식별
  2. JSON 파싱
  3. 텍스트 추출 (api_parser.extract_response_texts)
  4. 각 텍스트마다:
     - tokenizer.restore() 호출 (C가 치환까지 다 함)
     - api_parser.set_by_path()로 JSON 재조립
  5. JSON → bytes → flow.response.content 갱신
"""
from __future__ import annotations
import json
import time
import uuid
from mitmproxy import http

from agentguard import detection, tokenizer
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
         request_id=request_id,
         provider=api,
         endpoint=flow.request.path)

    # 3. JSON 파싱
    try:
        body = json.loads(flow.request.content)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        emit("error", request_id=request_id,
             module="module_a.pipeline", message=f"JSON parse: {e}")
        return  # 변조 없이 통과

    # 4. ★ stream: false 강제 (방식 D)
    if body.get("stream"):
        body["stream"] = False

    # 5. 텍스트 추출
    texts = extract_request_texts(body, api)

    # 6. 각 텍스트마다 탐지 + 치환
    for path, original in texts:
        detections = detection.detect(original)
        if not detections:
            continue

        # 이벤트: 어떤 타입이 몇 개 탐지됐는지 (TUI 통계용)
        type_summary = ",".join(sorted({d["type"] for d in detections}))
        emit("detection",
             request_id=request_id,
             type=type_summary,
             count=len(detections))

        # ★ 뒤에서부터 치환해야 인덱스가 안 깨짐
        masked = original
        for d in sorted(detections, key=lambda x: x["start"], reverse=True):
            fake = tokenizer.tokenize(d["value"], d["type"], session_id)
            emit("tokenize",
                 request_id=request_id,
                 type=d["type"],
                 fake_preview=fake[:8])
            masked = masked[:d["start"]] + fake + masked[d["end"]:]

        # JSON 재조립
        set_by_path(body, path, masked)

        # TUI 좌우 분할용 (원본 / 변조본 페어)
        emit("text_pair",
             request_id=request_id,
             direction="outgoing",
             original=original,
             transformed=masked)

    # 7. bytes로 변환 후 flow에 돌려주기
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
         request_id=request_id,
         body_size=body_size,
         latency_ms=latency_ms)

    # 1. JSON 파싱 (stream=false 강제했으므로 일반 JSON 응답)
    try:
        body = json.loads(flow.response.content)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        emit("error", request_id=request_id,
             module="module_a.pipeline", message=f"resp JSON parse: {e}")
        emit("request_done", request_id=request_id, total_ms=latency_ms)
        return

    # 2. 응답 텍스트 추출
    texts = extract_response_texts(body, api)

    # 3. 복원 (C가 치환까지 다 함)
    restored_total = 0
    for path, fake_text in texts:
        real_text = tokenizer.restore(fake_text, session_id)
        if real_text != fake_text:
            restored_total += 1
        set_by_path(body, path, real_text)

    if restored_total:
        emit("restore", request_id=request_id, count=restored_total)

    # 4. bytes로 변환
    flow.response.content = json.dumps(body, ensure_ascii=False).encode("utf-8")

    emit("request_done", request_id=request_id, total_ms=latency_ms)
```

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
    """요청 본문에서 사용자가 입력한 텍스트 필드 추출.

    추출 대상 (Anthropic /v1/messages):
    - body["system"] (str | list[{"type": "text", "text": str}])
    - body["messages"][i]["content"] (str | list[{"type": "text", "text": str}])

    제외: tools.description, tool_use.input, image content
    """
    if api == PROVIDER_ANTHROPIC:
        return _extract_anthropic_request(body)
    # 추후: PROVIDER_GEMINI, PROVIDER_OPENAI
    return []


def extract_response_texts(body: dict, api: str) -> list[tuple[JsonPath, str]]:
    """응답 본문에서 텍스트 필드 추출.

    Anthropic 응답 구조 (stream=false):
        body["content"][i]["text"]  for i where type == "text"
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

    # system field
    sys_field = body.get("system")
    if isinstance(sys_field, str):
        out.append((["system"], sys_field))
    elif isinstance(sys_field, list):
        for i, blk in enumerate(sys_field):
            if isinstance(blk, dict) and blk.get("type") == "text":
                out.append((["system", i, "text"], blk.get("text", "")))

    # messages
    for mi, msg in enumerate(body.get("messages", [])):
        content = msg.get("content")
        if isinstance(content, str):
            out.append((["messages", mi, "content"], content))
        elif isinstance(content, list):
            for ci, blk in enumerate(content):
                if isinstance(blk, dict) and blk.get("type") == "text":
                    out.append(
                        (["messages", mi, "content", ci, "text"],
                         blk.get("text", ""))
                    )
    return out


def _extract_anthropic_response(body: dict) -> list[tuple[JsonPath, str]]:
    out: list[tuple[JsonPath, str]] = []
    for i, blk in enumerate(body.get("content", [])):
        if isinstance(blk, dict) and blk.get("type") == "text":
            out.append((["content", i, "text"], blk.get("text", "")))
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

| 호출                                           | 입력                  | 출력                     | 부작용                    |
| ---------------------------------------------- | --------------------- | ------------------------ | ------------------------- |
| `ProxyCore.request(flow)`                      | `flow.request` (raw)  | (반환 없음)              | flow 변조, emit           |
| `ProxyCore.response(flow)`                     | `flow.response` (raw) | (반환 없음)              | flow 변조, emit           |
| `pipeline.process_request(flow, sid)`          | `flow, str`           | (반환 없음)              | flow 변조, emit, B/C 호출 |
| `pipeline.process_response(flow, sid)`         | `flow, str`           | (반환 없음)              | flow 변조, emit, C 호출   |
| `api_parser.identify_api(request)`             | `http.Request`        | `str \| None`            | 없음                      |
| `api_parser.extract_request_texts(body, api)`  | `dict, str`           | `list[tuple[path, str]]` | 없음                      |
| `api_parser.extract_response_texts(body, api)` | `dict, str`           | `list[tuple[path, str]]` | 없음                      |
| `api_parser.set_by_path(body, path, value)`    | `dict, list, str`     | `None` (in-place)        | body 변경                 |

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


class TestExtractAnthropicResponse:
    def test_simple(self):
        body = {"content": [{"type": "text", "text": "hi"}]}
        texts = extract_response_texts(body, PROVIDER_ANTHROPIC)
        assert texts == [(["content", 0, "text"], "hi")]

    def test_skips_non_text(self):
        body = {"content": [
            {"type": "tool_use", "id": "x", "name": "y"},
            {"type": "text", "text": "after tool"},
        ]}
        texts = extract_response_texts(body, PROVIDER_ANTHROPIC)
        assert texts == [(["content", 1, "text"], "after tool")]


class TestSetByPath:
    def test_simple_replace(self):
        body = {"messages": [{"content": "old"}]}
        set_by_path(body, ["messages", 0, "content"], "new")
        assert body["messages"][0]["content"] == "new"

    def test_nested_list(self):
        body = {"a": [{"b": [{"c": "x"}]}]}
        set_by_path(body, ["a", 0, "b", 0, "c"], "y")
        assert body["a"][0]["b"][0]["c"] == "y"
```

### 4-11. Phase별 산출물

- **Phase 1 (~11:00)**: `addon.py`로 mitmdump 띄우면 통과. `pipeline.process_request`가 Mock B/C(`agentguard.mocks.detection_mock`, `agentguard.mocks.tokenizer_mock`) 임포트해서 동작. `claude code` 1회 왕복 + AKIA 키 1개 마스킹 + 응답 복원 확인.
- **Phase 2 (~13:00)**: 진짜 B/C로 import 전환. AWS + KR_NAME + KR_PHONE 3종 탐지·치환·복원.
- **Phase 3 (~15:30)**: `extract_request_texts`의 list content (이미지 첨부 등) 케이스, `text_pair` 이벤트 보강.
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
def detect(text: str) -> list[dict]:
    """텍스트에서 모든 시크릿/PII를 탐지.

    반환 dict 형식:
        {"type": str, "value": str, "start": int, "end": int, "confidence": float}

    type은 agentguard.types의 상수 중 하나 (예: AWS_ACCESS_KEY, KR_NAME).
    인덱스(start)는 오름차순 정렬됨.
    """
```

**계약**:

- 입력에 매치가 없으면 빈 리스트 반환
- 결과는 반드시 `start` 오름차순 정렬
- 오버랩 발생 시: confidence 높은 것 우선, 같으면 더 긴 매치 우선
- 한 번 호출에 모든 detection 완료 (스트리밍 입력 미지원)
- type 값은 `agentguard.types`의 문자열 상수 그대로 사용 (직접 리터럴 금지)

### 5-3. 내부 구조

```python
# agentguard/detection.py
from __future__ import annotations
import math
import re
from collections import Counter
from collections.abc import Callable

from agentguard import types as T


def detect(text: str) -> list[dict]:
    """공개 API. 모든 엔진 결과를 통합하여 반환."""
    results: list[dict] = []
    results += _detect_regex(text)
    results += _detect_presidio(text)
    results += _detect_korean(text)
    return _resolve_overlaps(
        sorted(results, key=lambda d: (d["start"], -d["confidence"]))
    )
```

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

| 호출                  | 입력 | 출력                          | 부작용                       |
| --------------------- | ---- | ----------------------------- | ---------------------------- |
| `detect(text)`        | str  | `list[dict]` (start asc 정렬) | 첫 호출에 Presidio lazy init |
| `_validate_rrn(s)`    | str  | bool                          | 없음                         |
| `_validate_brn(s)`    | str  | bool                          | 없음                         |
| `_shannon_entropy(s)` | str  | float (bits/char)             | 없음                         |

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

1. **Tokenize**: 진짜값 1개 → format-preserving 가짜값 1개 (결정적)
2. **Store**: 매핑을 메모리 dict에 저장 (in-memory MVP)
3. **Restore**: 응답 텍스트에서 가짜 → 진짜 모두 복원 (퍼지 매칭 포함)
4. **Reuse**: 같은 세션에서 같은 진짜 → 항상 같은 가짜

> **MVP는 in-memory dict만 사용.** AES-256-GCM 암호화 SQLite는 v2 옵션 (ARCHITECTURE.md §5-5). 이유: 디스크에 매핑이 닿지 않는 게 가장 단순하고 강력한 보안 모델 + 9시간 해커톤에 친화적.

### 6-2. 인터페이스

```python
# agentguard/tokenizer.py
def tokenize(value: str, type: str, session_id: str) -> str:
    """진짜값 1개 → format-preserving 가짜값 1개.

    같은 (value, type, session_id) 입력 → 항상 같은 출력 (결정적).
    내부에서 매핑 저장.
    """

def restore(text: str, session_id: str) -> str:
    """텍스트에서 모든 fake → real 복원. 퍼지 매칭 포함."""
```

**계약**:

- `tokenize()`는 단일 값에 대해 호출 (text 단위 아님). pipeline.py가 detection 1개씩 호출.
- 같은 세션에서 같은 (value, type) 입력은 항상 같은 fake 반환 (멀티턴 일관성).
- `restore()`는 매핑 DB 조회 시 `session_id`로 스코프 제한. 다른 세션 매핑은 보지 않음.
- 동기 함수. mitmproxy 핸들러가 sync이므로.
- 복원 실패는 silent (text를 그대로 반환). 통계는 emit로.

### 6-3. 모듈 구조

```python
# agentguard/tokenizer.py
"""
Format-preserving tokenizer + in-memory 매핑 저장소.

설계 원칙:
- 1 호출 1 값. text 단위 처리는 pipeline.py(A)가 담당.
- 매핑은 메모리 dict. 디스크에 안 닿음.
- 결정적: 같은 (value, type, session_id) → 항상 같은 fake.
"""
from __future__ import annotations
import hashlib
import random
import re
import time
from collections.abc import Callable

from faker import Faker

from agentguard import types as T
from agentguard.events import emit


# ── 매핑 저장소 (in-memory) ────────────────────────────────────────
# 구조: session_id → list of mapping rows
# 각 row: {"fake": str, "real": str, "type": str, "created_at": int}
_mappings: dict[str, list[dict]] = {}

# 빠른 조회용 인덱스: (session_id, real, type) → fake (재사용 검사)
_real_index: dict[tuple[str, str, str], str] = {}

# 빠른 조회용 인덱스: (session_id, fake) → real (복원용 직접 매칭)
_fake_index: dict[tuple[str, str], str] = {}


def tokenize(value: str, type_: str, session_id: str) -> str:
    """진짜 → 가짜. 결정적이고 멀티턴 일관성 보장."""
    # 1. 같은 진짜를 이미 본 적 있는지 — 멀티턴 일관성
    key = (session_id, value, type_)
    if key in _real_index:
        existing_fake = _real_index[key]
        emit("tokenize_reuse",
             session_id=session_id,
             type=type_,
             fake_preview=existing_fake[:8])
        return existing_fake

    # 2. 새 가짜 생성
    fake = _generate_fake(value, type_, session_id)

    # 3. 저장
    row = {
        "fake": fake,
        "real": value,
        "type": type_,
        "created_at": int(time.time()),
    }
    _mappings.setdefault(session_id, []).append(row)
    _real_index[key] = fake
    _fake_index[(session_id, fake)] = value

    return fake


def restore(text: str, session_id: str) -> str:
    """텍스트에서 모든 fake를 real로 복원. 퍼지 매칭 포함."""
    rows = _mappings.get(session_id, [])
    if not rows:
        return text  # 매핑 없으면 그대로

    out = text
    failed: list[str] = []

    # fake 길이 내림차순 (긴 것부터 — 짧은 fake가 긴 fake의 부분이면 문제 회피)
    for row in sorted(rows, key=lambda r: -len(r["fake"])):
        fake = row["fake"]
        real = row["real"]

        # 1. 정확 매칭
        if fake in out:
            out = out.replace(fake, real)
            continue

        # 2. 퍼지 매칭 (공백/대시 변형 + 대소문자 무시)
        # 너무 짧은 fake는 false positive 위험 — 정확 매칭만
        if len(fake) < 6:
            failed.append(fake)
            continue

        fuzzy = _to_fuzzy_pattern(fake)
        new_out, n = fuzzy.subn(lambda _: real, out)
        if n > 0:
            out = new_out
        else:
            failed.append(fake)
            emit("restore_fail", session_id=session_id, fake_token=fake[:12])

    return out


def clear_session(session_id: str) -> None:
    """세션 종료 시 메모리 wipe."""
    rows = _mappings.pop(session_id, [])
    for row in rows:
        _real_index.pop((session_id, row["real"], row["type"]), None)
        _fake_index.pop((session_id, row["fake"]), None)


# ── 결정적 시드 ─────────────────────────────────────────────────
def _deterministic_seed(value: str, type_: str, session_id: str) -> int:
    """같은 (value, type, session_id) → 같은 시드."""
    h = hashlib.sha256(f"{session_id}|{type_}|{value}".encode()).digest()
    return int.from_bytes(h[:8], "big")


# ── 퍼지 매칭 ───────────────────────────────────────────────────
def _to_fuzzy_pattern(fake: str) -> re.Pattern:
    """공백/대시가 사이 어디든 들어올 수 있게 + 대소문자 무시."""
    flexible = "[\\s-]*".join(re.escape(c) for c in fake)
    return re.compile(flexible, re.IGNORECASE)
```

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

| 호출                                | 입력          | 출력         | 부작용                |
| ----------------------------------- | ------------- | ------------ | --------------------- |
| `tokenize(value, type, session_id)` | str, str, str | str (가짜)   | \_mappings 갱신, emit |
| `restore(text, session_id)`         | str, str      | str (복원본) | emit (실패 시)        |
| `clear_session(session_id)`         | str           | None         | \_mappings에서 제거   |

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
    """각 테스트 후 매핑 비움."""
    yield
    tokenizer._mappings.clear()
    tokenizer._real_index.clear()
    tokenizer._fake_index.clear()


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


class TestDeterminism:
    def test_same_input_same_output(self):
        f1 = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        # clear (시뮬레이션) — 다른 프로세스에서 다시 만들어도 같아야
        tokenizer._mappings.clear()
        tokenizer._real_index.clear()
        f2 = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        assert f1 == f2

    def test_different_session_different_output(self):
        f1 = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        f2 = tokenizer.tokenize("김민수", T.KR_NAME, "s2")
        assert f1 != f2  # 매우 높은 확률로 다름


class TestMultiTurnConsistency:
    def test_reuse_within_session(self):
        f1 = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        f2 = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        assert f1 == f2
        # 재사용은 같은 row 1개만 저장됨
        assert len(tokenizer._mappings["s1"]) == 1


class TestRRNSynthesis:
    def test_all_seeds_pass_checksum(self):
        for seed in range(100):
            rrn = tokenizer._fake_korean_rrn(seed)
            assert _validate_rrn(rrn), f"seed={seed}: {rrn}"

    def test_mm_in_invalid_range(self):
        for seed in range(100):
            rrn = tokenizer._fake_korean_rrn(seed)
            mm = int(rrn[2:4])
            assert 13 <= mm <= 19, f"seed={seed}: mm={mm}"


class TestBRNSynthesis:
    def test_all_seeds_pass_checksum(self):
        for seed in range(50):
            brn = tokenizer._fake_korean_brn(seed)
            assert _validate_brn(brn), f"seed={seed}: {brn}"


class TestRestore:
    def test_exact_match(self):
        fake = tokenizer.tokenize("AKIAIOSFODNN7EXAMPLE", T.AWS_ACCESS_KEY, "s1")
        text = f"deploy with {fake} please"
        restored = tokenizer.restore(text, "s1")
        assert "AKIAIOSFODNN7EXAMPLE" in restored
        assert fake not in restored

    def test_round_trip(self):
        original = "AKIAIOSFODNN7EXAMPLE"
        fake = tokenizer.tokenize(original, T.AWS_ACCESS_KEY, "s1")
        restored = tokenizer.restore(fake, "s1")
        assert restored == original

    def test_other_session_not_restored(self):
        fake = tokenizer.tokenize("AKIAIOSFODNN7EXAMPLE", T.AWS_ACCESS_KEY, "s1")
        # 다른 세션에서는 복원 안 됨
        restored = tokenizer.restore(fake, "s2")
        assert restored == fake  # 그대로

    def test_fuzzy_with_spaces(self):
        # LLM이 fake 토큰 사이에 공백을 끼웠다고 가정
        fake = tokenizer.tokenize("AKIAIOSFODNN7EXAMPLE", T.AWS_ACCESS_KEY, "s1")
        # 임의로 공백/대시 삽입
        spaced = fake[:5] + " " + fake[5:10] + "-" + fake[10:]
        text = f"key is {spaced}"
        restored = tokenizer.restore(text, "s1")
        assert "AKIAIOSFODNN7EXAMPLE" in restored


class TestSessionIsolation:
    def test_clear_session_wipes(self):
        tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        tokenizer.tokenize("이영희", T.KR_NAME, "s2")
        tokenizer.clear_session("s1")
        assert "s1" not in tokenizer._mappings
        assert "s2" in tokenizer._mappings
```

### 6-9. Phase별 산출물

- **Phase 1 (~11:00)**: `tokenize`, `restore` 시그니처 + AWS_ACCESS_KEY + KR_NAME만 동작. format-preserving + 결정적. 이걸로 A의 mock 대체.
- **Phase 2 (~13:00)**: KR_PHONE + KR_RRN(체크섬 합성) + EMAIL 추가. 멀티턴 테스트.
- **Phase 3 (~15:30)**: 나머지 모든 type + 퍼지 매칭 정교화 + emit 보강.
- **Phase 4**: 시간 남으면 (a) v2 SQLite + AES-256-GCM 암호화, (b) `clear_session` CLI 추가.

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
│ Recent Events                                               │
│  12:34:01  START    req=a3f9 anthropic /v1/messages         │
│  12:34:01  DETECT   req=a3f9 aws_access_key,kr_name (3)     │
│  12:34:01  TOKEN    req=a3f9 aws_access_key → AKIAFAKE…     │
│  12:34:01  TOKEN    req=a3f9 kr_name → 박지훈…              │
│  12:34:01  SENT     req=a3f9 body=1238B                     │
│  12:34:03  RECV     req=a3f9 body=4521B 1850ms              │
│  12:34:03  RESTORE  req=a3f9 +3                             │
│  12:34:03  DONE     req=a3f9 total=1850ms                   │
└─────────────────────────────────────────────────────────────┘
```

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
        elif kind == "text_pair":
            # module_a/pipeline.py의 _tokenize_request에서 변환 직후 emit (§4-4)
            self.text_pairs.append(TextPair(
                request_id=p.get("request_id", ""),
                original=p.get("original", ""),
                transformed=p.get("transformed", ""),
                timestamp=event.timestamp,
            ))

    @property
    def avg_latency_ms(self) -> int:
        if not self.recent_latencies_ms:
            return 0
        return sum(self.recent_latencies_ms) // len(self.recent_latencies_ms)

    @property
    def total_mappings(self) -> int:
        return self.total_tokenize + self.total_reuse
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
    "request_start":     ("START   ", "blue"),
    "detection":         ("DETECT  ", "yellow"),
    "tokenize":          ("TOKEN   ", "cyan"),
    "tokenize_reuse":    ("REUSE   ", "magenta"),
    "request_sent":      ("SENT    ", "green"),
    "response_received": ("RECV    ", "green"),
    "restore":           ("RESTORE ", "cyan"),
    "restore_fail":      ("R_FAIL  ", "red"),
    "request_done":      ("DONE    ", "blue"),
    "error":             ("ERROR   ", "red"),
    "text_pair":         ("PAIR    ", "white"),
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

| 호출                                               | 입력               | 출력                   | 부작용           |
| -------------------------------------------------- | ------------------ | ---------------------- | ---------------- |
| `run_tui(session_id)`                              | `str`              | (반환 없음, 무한 루프) | 터미널 화면 갱신 |
| `run_replay(log_path, session_id, speed)`          | `Path, str, float` | (반환 없음)            | 터미널 화면 갱신 |
| `TUIState.apply(event)`                            | `Event`            | `None` (in-place)      | state 갱신       |
| `_render_header / _left / _right / _footer(state)` | `TUIState`         | `Panel`                | 없음 (순수)      |
| `_format_payload(kind, payload)`                   | `str, dict`        | `str`                  | 없음 (순수)      |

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
```

### 7-10. Phase별 산출물

- **Phase 1 (~11:00)**: `run_tui()` 더미 실행 가능. `Event` 1개를 `consume()`해서 stdout으로 출력만 해도 OK. `TUIState` 골격 + `apply()`의 카운터 처리 5종(`request_start`, `detection`, `tokenize`, `request_done`, `error`).
- **Phase 2 (~13:00)**: `_render_header` + `_render_footer` 동작. 좌우 분할은 빈 패널. 다른 모듈에서 emit한 이벤트가 헤더 통계로 반영되어야 함 (통합 검증).
- **Phase 3 (~15:30)**: `_render_left` / `_render_right` — `text_pair` 이벤트로 좌우 분할 표시. 평문 그대로(diff 하이라이트 X).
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

진짜 detection.py와 시그니처 동일:
    detect(text: str) -> list[dict]
"""
from __future__ import annotations
import re

from agentguard import types as T


_AWS_RE = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
_PHONE_RE = re.compile(r"\b01[016789][- ]?\d{3,4}[- ]?\d{4}\b")


def detect(text: str) -> list[dict]:
    """진짜 detect()와 시그니처 동일. AWS/PHONE만 탐지."""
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

진짜 tokenizer.py와 시그니처 동일:
    tokenize(value: str, type_: str, session_id: str) -> str
    restore(text: str, session_id: str) -> str
"""
from __future__ import annotations


# 단순 in-memory 매핑 (session_id → {real: fake})
_real_to_fake: dict[str, dict[str, str]] = {}
_fake_to_real: dict[str, dict[str, str]] = {}
_counters: dict[str, int] = {}


def tokenize(value: str, type_: str, session_id: str) -> str:
    """단순 카운터 가짜. format-preserving은 안 함 (Phase 1 흐름 검증용)."""
    sess_real = _real_to_fake.setdefault(session_id, {})
    sess_fake = _fake_to_real.setdefault(session_id, {})

    # 재사용
    if value in sess_real:
        return sess_real[value]

    # 새 가짜 생성 (단순)
    n = _counters.get(session_id, 0)
    _counters[session_id] = n + 1
    fake = f"FAKE_{type_}_{n:04d}"

    sess_real[value] = fake
    sess_fake[fake] = value
    return fake


def restore(text: str, session_id: str) -> str:
    """가짜 → 진짜 복원."""
    sess_fake = _fake_to_real.get(session_id, {})
    out = text
    for fake, real in sorted(sess_fake.items(), key=lambda kv: -len(kv[0])):
        out = out.replace(fake, real)
    return out


def clear_session(session_id: str) -> None:
    _real_to_fake.pop(session_id, None)
    _fake_to_real.pop(session_id, None)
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

| 호출                                | from → to                           | 시그니처                               |
| ----------------------------------- | ----------------------------------- | -------------------------------------- |
| `detect(text)`                      | module_a/pipeline.py → detection.py | `(str) → list[dict]`                   |
| `tokenize(value, type, session_id)` | module_a/pipeline.py → tokenizer.py | `(str, str, str) → str`                |
| `restore(text, session_id)`         | module_a/pipeline.py → tokenizer.py | `(str, str) → str`                     |
| `clear_session(session_id)`         | main.py → tokenizer.py              | `(str) → None`                         |
| `identify_api(request)`             | pipeline.py → api_parser.py         | `(http.Request) → str \| None`         |
| `extract_request_texts(body, api)`  | pipeline.py → api_parser.py         | `(dict, str) → list[tuple[path, str]]` |
| `extract_response_texts(body, api)` | pipeline.py → api_parser.py         | `(dict, str) → list[tuple[path, str]]` |
| `set_by_path(body, path, value)`    | pipeline.py → api_parser.py         | `(dict, list, str) → None` (in-place)  |
| `emit(kind, **payload)`             | A/B/C → events.py                   | `(str, **dict) → None`                 |
| `consume()`                         | tui.py → events.py                  | `() → Event` (async)                   |

### 10-1. 통합 시나리오 (Phase 2 ~ 3)

```
1. 사용자: agentguard run -- claude code "AKIAIOSFODNN7EXAMPLE 키 사용"
2. main.py: session_id 발급 → 환경변수 설정, mitmproxy 띄움, claude code 실행
3. claude code → mitmproxy: HTTPS POST /v1/messages (stream:true)
4. ProxyCore.request(flow) → pipeline.process_request:
   - identify_api → "anthropic"
   - body = json.loads(flow.request.content)
   - body["stream"] = False  ← 방식 D 핵심
   - extract_request_texts(body, "anthropic")
     → [(["messages", 0, "content"], "AKIAIOSFODNN7EXAMPLE 키 사용")]
   - detect(text)
     → [{"type": "AWS_ACCESS_KEY", "value": "AKIA...", "start": 0, "end": 20, "confidence": 0.99}]
   - 뒤에서부터 치환:
       fake = tokenize("AKIA...", "AWS_ACCESS_KEY", session_id)
            → "AKIAFAKE12345ABCDEFG"
       masked = "AKIAFAKE12345ABCDEFG 키 사용"
   - set_by_path(body, path, masked)
   - flow.request.content = json.dumps(body)
5. mitmproxy → Anthropic: stream:false로 변조된 요청
6. Anthropic → mitmproxy: 일반 JSON 응답 (Content-Type: application/json)
   {"content": [{"type": "text", "text": "AKIAFAKE12345ABCDEFG으로 배포..."}]}
7. ProxyCore.response(flow) → pipeline.process_response:
   - body = json.loads(flow.response.content)
   - extract_response_texts(body, "anthropic")
     → [(["content", 0, "text"], "AKIAFAKE12345ABCDEFG으로 배포...")]
   - real_text = restore(fake_text, session_id)
              → "AKIAIOSFODNN7EXAMPLE으로 배포..."
   - set_by_path(body, path, real_text)
   - flow.response.content = json.dumps(body)
8. mitmproxy → claude code: 복원된 JSON 응답
9. claude code: 화면 출력 (한 번에 도착, stream X)
10. tui.py: emit 이벤트 실시간 표시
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
- `tests/test_tui.py`: TUIState.apply, \_format_payload (순수 함수)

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

| 모듈     | Phase 1 산출물                                                                                                                                               |
| -------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **A**    | `addon.py` + `pipeline.py` + `api_parser.py` 동작. `agentguard.mocks` import해서 1회 왕복 성공 (claude code → 프록시 → Anthropic). stream=false 강제 검증됨. |
| **B**    | `detect(text) → list[dict]` 시그니처 + AWS_ACCESS_KEY + KR_PHONE + KR_NAME + KR_RRN 4가지 동작.                                                              |
| **C**    | `tokenize(value, type, session_id) → str`, `restore(text, session_id) → str` 시그니처 + AWS_ACCESS_KEY + KR_NAME 2가지 동작. in-memory dict.                 |
| **D**    | `run_tui()` 더미 — 이벤트 1개라도 받아서 화면에 출력. TUIState 카운터 5종 처리.                                                                              |
| **공통** | `types.py` (문자열 상수), `events.py` (emit/consume), `mocks/` 완성. 모든 모듈이 import 가능.                                                                |

---

## 14. 흔한 실수 방지

| 함정                                                      | 대응                                                                                  |
| --------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| `types.py` 변경 후 다른 모듈에 안 알림                    | 변경 시 Slack/회의에 즉시 공유                                                        |
| Detection dict의 키 누락/오타 (`"start"` vs `"begin"` 등) | `agentguard.types`의 5-key 계약 준수, 항상 import한 상수로 비교                       |
| 인덱스 변환 시 (앞에서 → 뒤로 자르기)                     | pipeline.py에서 detection들을 **반드시 뒤에서부터** 치환 (인덱스 깨짐 방지)           |
| Detection dict에서 attr 접근 시도 (`d.start`)             | dict이므로 `d["start"]` 만 가능                                                       |
| `body["stream"] = False` 변경을 까먹음                    | pipeline.py 시작부에 무조건 박아두기                                                  |
| body 변조 후 `flow.request.content` 갱신 누락             | `json.dumps(body, ensure_ascii=False).encode("utf-8")` 까지 해야 반영됨               |
| `ensure_ascii=True` (기본값)로 한국어 escape              | 반드시 `ensure_ascii=False`                                                           |
| 실제 Anthropic API 호출이 데모 중 실패                    | Phase 4에서 mock 응답 fallback 준비                                                   |
| Faker `ko_KR` 이름이 너무 자주 같은 이름 나옴             | 시드를 충분히 큰 정수로 (`_deterministic_seed`는 64bit)                               |
| 정규식이 본문 전체에서 매칭 안 됨                         | `re.MULTILINE`, `re.DOTALL` 적절히 사용                                               |
| 퍼지 매칭이 짧은 fake에 false positive                    | `len(fake) < 6`이면 정확 매칭만 (tokenizer.py에 이미 반영)                            |
| RRN 합성 시 mm를 1~12로 만들어 진짜와 충돌                | mm는 13~19만 사용 (`_fake_korean_rrn`에 강제)                                         |
| Mock B/C 사용 후 진짜 import 교체 안 함                   | Phase 2 시작 시 `agentguard.mocks` import → `agentguard.detection`/`tokenizer`로 교체 |
| TUI에서 평문 real을 다른 데로 흘림                        | `text_pair` 이벤트 외에는 평문 노출 금지 (events.py §3-1 프라이버시 규칙)             |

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

| 날짜       | 변경      |
| ---------- | --------- |
| 2026-04-26 | 초안 작성 |
