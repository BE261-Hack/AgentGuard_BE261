# AgentGuard — 설계 및 아키텍처 명세

> **문서 목적**: 9시간 해커톤의 전반(레포 셋업 → 개발 → 데모/발표)을 팀이 한 화면에서 공유하기 위한 마스터 문서. 코드 단 구현 디테일은 별도 문서(`IMPLEMENTATION.md`) 참고.

---

## 0. 한 줄 요약

> **사용자와 LLM 사이에 로컬 HTTPS 프록시를 두어, 송신 시 시크릿/PII를 포맷 보존 가짜값으로 치환하고 수신 시 원본으로 복원하는 에이전트-중립 데이터 가드.**

- **타겟 LLM 클라이언트**: cmux 환경에서 돌아가는 `claude code`, `codex`, `gemini`, `opencode` 등
- **타겟 LLM 서버**: Anthropic 우선, Gemini 차순
- **타겟 사용자**:
  - 시크릿을 매일 다루는 개인 개발자
  - AI 도구 도입 검토 중인 기업 보안팀
  - 한국 PII 외국 서버 전송이 부담스러운 국내 기업

---

## 1. 문제 정의

### 1-1. 상황

```
[로컬]                                 [LLM 서버]
cmux + claude code/codex   ─HTTPS─>   Anthropic / OpenAI
                           <─응답──
```

코딩 에이전트는 작업을 위해 `.env`, 소스코드, 고객 데이터를 그대로 LLM 서버에 전송한다. 한 번 전송된 데이터는 외부 서버 로그에 영구 저장된다.

### 1-2. 문제

- **컴플라이언스**: 삼성 2023년 ChatGPT 사내 금지 사건의 직접 원인
- **법적 리스크**: 한국 PII(주민번호, 이름, 전화번호)의 외국 서버 전송 — 적절한 동의·고지 없이 진행될 경우 개인정보보호법 저촉 가능
- **보안 사고**: LLM 서버 해킹 또는 응답 시 타 사용자에게 데이터 유출 (실제 발생 사례 있음)

### 1-3. 실제 사례

- **CVE-2025-59536**: 악성 레포 클론만으로 Claude Code를 통한 AWS 키 유출
- **CVE-2026-21852**: `ANTHROPIC_BASE_URL` 조작으로 API 키 탈취

### 1-4. ⚠️ 발표 시 정확성 주의 — 법적 리스크 표현

발표에서 "한국 PII 외국 서버 전송은 개인정보보호법 위반"이라고 단정 짓지 말 것. 정확히는:

- **개인정보보호법 제28조의8(국외 이전)**: 정보주체의 별도 동의·고지가 있으면 합법적으로 가능
- 실무 문제는 "**개발자 일상 워크플로우에서 매번 동의를 받는 것이 비현실적**"이라는 점

**올바른 표현 예시**:
> "동의·고지 절차가 현실적으로 어려운 개발자 워크플로우에서, 우리는 **default-safe**(기본 안전) 옵션을 제공합니다."
> "PII가 아예 외부로 나가지 않게 하면 동의 절차를 우회할 수 있습니다."

심사위원 중 법조인이 있을 경우 첫 번째 표현이 잡히지 않도록 주의.

---

## 2. 솔루션 정의 및 동작 흐름

### 2-1. 한 그림

```
사용자: "이 키로 배포해줘: AKIAIOSFODNN7EXAMPLE"
   │
   ▼
[AgentGuard]
   탐지: AKIA... (AWS Access Key)
   치환: AKIAFAKE12345...
   매핑 저장
   │
   │ "이 키로 배포해줘: AKIAFAKE12345..."  ← 가짜만 전송
   ▼
[Gemini / Anthropic 서버]  ← 진짜 키를 본 적 없음
   │
   │ "AKIAFAKE12345...을 사용해 배포 코드..."
   ▼
[AgentGuard]
   매핑 조회 → 복원
   │
   ▼
사용자: "AKIAIOSFODNN7EXAMPLE을 사용해 배포 코드..."  ← 원본 복원
```

---

## 3. 기술 아키텍처

### 3-1. 가로챔 메커니즘

- **방식**: `HTTPS_PROXY` 환경변수 + 로컬 CA 신뢰 (mitmproxy 표준)
- **타겟 프로세스**: cmux 자체가 아닌 **셸 안에서 돌아가는 CLI 프로세스** (`claude`, `codex`, `gemini`, `opencode`)
- **이유**: 모든 표준 HTTP 클라이언트는 `HTTPS_PROXY`를 인식 → 도구별 개별 지원 불필요

```
[cmux + zsh]
   환경변수: HTTPS_PROXY=localhost:8080
            HTTP_PROXY=localhost:8080
            NODE_EXTRA_CA_CERTS=~/.mitmproxy/mitmproxy-ca-cert.pem
            SSL_CERT_FILE=~/.mitmproxy/mitmproxy-ca-cert.pem
   ┌────────────────────────────────┐
   │ claude / codex / gemini / ...  │
   │ ──TLS₁──> AgentGuard ──TLS₂──────> 실제 서버
   │   가짜 인증서          진짜 인증서   │
   └────────────────────────────────┘
```

### 3-2. ⚠️ Node.js HTTPS_PROXY 인식 문제 (반드시 사전 검증)

**리스크**: claude code, codex CLI는 Node.js 기반이며, Node의 기본 `https`/`undici`/`node-fetch`는 환경변수 `HTTPS_PROXY`를 **자동으로 인식하지 않음**.

- Python의 `requests`/`httpx`: 자동 인식 ✅
- Node.js: SDK가 명시적으로 proxy agent를 설정해야 함 ❌

**검증 필요 사항** (Phase 0, 09:00 ~ 09:15 킥오프 시간 안에):

```bash
# 1. Anthropic Node SDK가 HTTPS_PROXY를 인식하는지 확인
HTTPS_PROXY=http://localhost:8080 claude code --version
# → mitmproxy 로그에 요청이 잡히면 OK
# → 잡히지 않으면 우회 필요
```

**우회 방법 (안 되는 경우)**:
1. `NODE_OPTIONS="--require global-agent/bootstrap"` + `GLOBAL_AGENT_HTTPS_PROXY=...`
2. 또는 시스템 PAC 파일 / OS 수준 프록시 설정 사용
3. 최후의 수단: Anthropic Python SDK 기반 데모 클라이언트 작성

**이게 안 되면 전체 라이프사이클이 안 굴러간다. 09:15 이전에 끝내라.**

### 3-3. ⚠️ TLS Pinning 사전 검증 (반드시 수행)

**리스크**: claude code, codex 등의 일부 빌드/버전이 TLS pinning을 박아두면 mitmproxy의 가짜 인증서로 핸드셰이크가 실패한다. 데모 직전 도구가 자동 업데이트되면 망한다.

**검증 절차** (Phase 0):

```bash
# 1. 데모용 도구 버전 확인 및 고정
claude code --version    # 예: 0.x.x
codex --version
gemini --version

# 2. 자동 업데이트 비활성화 (도구별 상이)
#   - claude code: ~/.config/claude/config.json에서 auto_update: false
#   - 또는 설치 디렉토리 권한 제거

# 3. mitmproxy 켠 상태에서 각 도구로 1회 정상 요청 흐름 확인
```

**확인 결과 기록**:

| 도구 | 버전 | TLS pinning | HTTPS_PROXY 인식 | 비고 |
| --- | --- | --- | --- | --- |
| claude code | _____ | ☐ 없음 ☐ 있음 | ☐ ☐ | |
| codex | _____ | ☐ 없음 ☐ 있음 | ☐ ☐ | |
| gemini | _____ | ☐ 없음 ☐ 있음 | ☐ ☐ | |

**모든 데모 도구의 버전을 lockfile로 첨부할 것** (`docs/demo-versions.txt`).

### 3-4. 대안 비교

| 방식 | 장점 | 단점 |
| --- | --- | --- |
| **HTTPS MITM** (선택) | 에이전트 종류 무관 | CA 1회 설치 필요 |
| SDK 포크 | 마찰 없음 | 도구마다 별도 작업 |
| 서버 사이드 필터 | 마찰 없음 | LLM 회사가 만들어야 함 |

### 3-5. 컴포넌트 구조

```
[Module A: Proxy Core (module_a/)]
   ├─ addon.py       — mitmproxy 진입점 (~30줄)
   ├─ pipeline.py    — 요청/응답 흐름 조율 (~120줄, 캐시 통합)
   └─ api_parser.py  — Anthropic JSON 처리 (~120줄)
       │
       │ ┌──────────────────────────────────────────────┐
       │ │ ★ turn_cache (공통)                          │
       │ │ get(sid, hash) → transformed | None          │
       │ │ put(sid, hash, transformed)                  │
       │ │ session_id → OrderedDict[hash → entry] (LRU) │
       │ └──────────────────────────────────────────────┘
       │
       │ detect_batch(texts, sid) → {"results": {hash: {detections}}}
       ▼
[Module B: Detection (detection.py)]──> [{type, value, start, end, confidence}, ...]
       │
       │ tokenize_batch(items, sid) → [{value, type_, fake}, ...]
       │ restore_batch(fakes, sid) → [{fake, real, type_}, ...]
       ▼
[Module C: Tokenizer (tokenizer.py)]──> 가짜 문자열 + SQLite (:memory:) 매핑
       │                                  PK (session_id, fake)
       │                                  IDX (session_id, real, type)
       │
       │ emit(kind, **payload)
       ▼
[Module D: TUI (tui.py)]
```

**핵심 책임 매트릭스**:

| 단계 | 담당 |
| --- | --- |
| TLS 핸드셰이크 / 복호화 / 재암호화 | mitmproxy |
| API 판별 (host/path 매칭) | A |
| JSON 파싱 / 재조립 | A |
| `stream: false` 강제 | A |
| 본문에서 텍스트 추출 / 경로 추적 | A |
| **텍스트 hash 계산 + 캐시 lookup** | **A (turn_cache 사용)** |
| **캐시 hit 시 즉시 반환** | **A** |
| **캐시 miss 시 결과 저장** | **A (turn_cache.put)** |
| 민감정보 탐지 | B (`detect_batch`) |
| 가짜값 생성 + SQLite 저장 | C (`tokenize_batch`) |
| 텍스트 치환 (요청) | A (B 결과 보고 A가 치환) |
| 매핑 lookup (응답) | C (`restore_batch` — `WHERE fake IN (...)`) |
| 텍스트 복원 (응답) | A (C 결과로 길이 내림차순 + 퍼지 매칭) |
| 이벤트 emit | A/B/C 모두 |
| 화면 표시 | D |

> **A가 직접 치환하고 C는 lookup/생성만 하는 설계의 이유**: B와 C를 독립 개발 가능하게 하기 위함. C가 B를 직접 호출하면 C 담당자가 B 완성을 기다려야 함. 현재 방식은 A가 B/C/turn_cache를 각각 호출하므로 4명이 동시에 작업 가능.

### 3-6. ⭐ Anthropic API의 stateless 특성과 전체 히스토리 처리

Anthropic API는 **stateless**다. 서버에 "대화 세션"이 없고, 클라이언트(claude code)가 매 요청마다 **이전 대화 전체**를 `messages` 배열에 담아 보낸다.

**예시 — 두 번째 요청의 body**:

```json
{
  "model": "claude-sonnet-4",
  "stream": true,
  "messages": [
    {"role": "user",      "content": "AKIAIOSFODNN7EXAMPLE로 김민수에게 배포해줘"},
    {"role": "assistant", "content": "AKIAIOSFODNN7EXAMPLE을 사용해 김민수님께..."},
    {"role": "user",      "content": "그럼 박영희한테도 보내줘"}
  ]
}
```

**의미**: AgentGuard는 **매 요청마다 전체 히스토리(N개 메시지)를 모두 처리**해야 한다. 이전 턴의 user/assistant 메시지에 시크릿이 있으면 거기서도 탐지·치환된다.

#### 다행히 자동으로 동작하는 부분

- claude code가 응답을 받을 때 우리가 이미 fake → real 복원했으므로 claude code 내부 히스토리에는 **진짜 값**이 저장됨
- 다음 턴에 claude code가 그걸 그대로 다시 보냄 → 우리가 다시 탐지·치환
- **결정적 해싱(`tokenizer._deterministic_seed`)** 덕분에 같은 진짜 → 항상 같은 가짜 → 멀티턴 일관성 보장 (시나리오 C의 핵심)

#### ⚠️ 처리해야 하는 4가지 콘텐츠 타입

`messages[i].content`는 string일 수도 있고 list일 수도 있다. list일 때 각 블록의 `type`에 따라 처리 분기:

| content 블록 type | 안에 들어있는 텍스트 | 처리 필수? | 비고 |
| --- | --- | --- | --- |
| `"text"` | `text` 필드 | ✅ | 기본 케이스 |
| `"tool_result"` | `content` 필드 (str 또는 list) | ✅ **필수** | **claude code가 `.env` 등 파일을 읽은 결과** — 시크릿 누출의 주 통로 |
| `"tool_use"` | `input` 필드 (dict의 string 값들) | ✅ **필수** | claude code가 도구에 전달하는 인자 (예: 파일 경로, 명령어) |
| `"image"` | base64 이미지 | ❌ | v2 (OCR 필요) |

**왜 `tool_result`가 핵심인가**:

claude code의 실제 사용 패턴 95%는 다음 흐름:
1. 사용자: "이 .env 파일 읽고 boto3 코드 짜줘"
2. claude code → Anthropic: "Read 도구 사용 요청"
3. Anthropic → claude code: `tool_use` 응답 (파일 읽으라는 지시)
4. claude code: 로컬에서 `.env` 읽음
5. **claude code → Anthropic: `tool_result`에 .env 내용 그대로 담아 전송** ← ★ 시크릿 노출 시점
6. Anthropic이 코드 생성

5번에서 우리가 가로채지 않으면 **시나리오 A 데모(.env 파일 읽기)가 무용지물**이 된다. AgentGuard의 가장 중요한 사용 케이스를 막지 못함.

→ IMPLEMENTATION.md §4-5의 `_extract_anthropic_request`/`_extract_anthropic_response`는 4가지 타입을 모두 처리한다.

#### claude code 디스크 캐시 위험 (발표 Q&A 대비)

claude code는 **모든 대화를 자동으로 로컬 디스크에 저장**한다 (확인됨):

| 위치 | 내용 |
| --- | --- |
| `~/.claude/projects/<project>/<session-id>.jsonl` | 세션의 완전한 대화 전문 (user/assistant 메시지 + tool_use + tool_result 전부) |
| `~/.claude/history.jsonl` | 모든 세션의 슬래시 명령어/프롬프트 인덱스 |
| `~/.claude/todos/{session-id}-*.json` | 세션별 todo 리스트 |

**의미**: 우리가 응답을 가짜→진짜로 복원해서 claude code에 전달하므로, 위 JSONL에는 **진짜 시크릿이 평문으로 저장**된다. 예를 들어:
- 사용자가 `.env` 읽기 시킴 → claude code가 실제 키를 읽어서 `tool_result`로 LLM에 전송
- AgentGuard가 가로채 fake로 치환 → Anthropic 서버에는 fake만 도달 ✅
- 응답을 fake → real로 복원 → claude code에 전달
- claude code가 응답을 받으면 **진짜 키가 포함된 채로 JSONL에 저장됨** ❌

**스코프 명확화**:
- AgentGuard가 막는 것: **네트워크 단** (외부 LLM 서버 로그에 영구 저장되는 위험)
- AgentGuard가 안 막는 것: **로컬 디스크** (사용자 통제하 영역, FileVault 등으로 보호)

이 구분은 약점이 아니라 **의도적 스코프 한정**이다. 한 번 외부 서버에 보낸 데이터는 회수 불가능 vs 로컬 디스크는 사용자가 언제든 삭제·암호화 가능.

**v2 로드맵**: `agentguard sanitize ~/.claude/projects/` 명령으로 기존 저장된 JSONL을 일괄 마스킹하는 사후(post-hoc) sanitization 기능. 마스킹 매핑 DB와 같은 결정적 해싱을 사용하면 멀티턴 일관성도 유지 가능.

발표 답변:
> "솔직히 말씀드리면 claude code는 모든 대화를 `~/.claude/projects/`에 평문 JSONL로 저장합니다. AgentGuard는 의도적으로 **네트워크 단**만 보호합니다 — 외부 서버 로그는 한 번 나가면 회수 불가능하고 통제 불가능하지만, 로컬 디스크는 사용자가 통제할 수 있기 때문입니다. v2에서 로컬 JSONL 사후 마스킹을 추가할 계획입니다."

### 3-7. ⭐ Multi-Turn Cache — turn_cache

§3-6의 stateless API 특성에서 자연스럽게 따라오는 핵심 최적화.

#### 동기

claude code가 매 요청에 전체 히스토리를 다시 보내므로, 5턴 시점에는 9개 메시지(이전 4턴의 user/assistant + 새 1개), 10턴 시점에는 19개 메시지를 매번 재처리해야 한다. 캐시 없이는:

- N턴 대화 = N배 처리 부하
- 정규식 50+ + Presidio + 한국어 탐지가 매 메시지마다 누적
- 데모가 진행될수록 점점 느려짐 → **시나리오 C(멀티턴) 데모 위협**

#### 핵심 통찰

claude code의 동작:
1. 1턴 응답: 우리가 fake → real 복원해서 클라이언트에 전달
2. claude code: 받은 응답(real 포함)을 내부 history에 저장
3. 2턴 요청: messages 배열에 1턴 user + **real이 포함된 1턴 assistant** + 2턴 user
4. 우리: 다시 들어온 1턴 메시지들을 또 처리

→ **이전 턴 메시지의 텍스트는 매 요청에 동일하게 반복 등장**. SHA-256 hash 기반 캐시로 즉시 식별 가능.

#### 데이터 구조

```python
# session_id → OrderedDict[text_hash → cache_entry]
turn_cache: dict[str, OrderedDict[str, dict]] = {}

cache_entry = {
    "transformed": str,    # 가짜로 치환된 텍스트 (캐시의 본질적 가치)
    "created_at": int,
}
```

**저장 정책**:
- 키: `sha256(text).hexdigest()` — 64자리 16진수
- 원본 텍스트는 저장하지 않음 (보안 — 디스크 미접촉 메시지 유지)
- 치환 결과만 저장 (캐시의 본질)
- LRU eviction: 세션당 최대 1000개

#### 적용 범위

**요청 캐시만 채택, 응답 캐시는 제외**.

이유 — 응답 텍스트(fake 포함)와 다음 턴 요청에 다시 들어오는 같은 메시지(real 포함)는 텍스트 자체가 다르므로 hash가 다름:

| 시점 | 텍스트 | hash 키 |
|---|---|---|
| 1턴 응답 처리 | `"AKIAFAKE12345로 김민수님께..."` (fake 포함) | hash_1 |
| 2턴 요청 처리 (같은 1턴 응답이 다시 옴) | `"AKIAIOSFODNN7EXAMPLE로 김민수님께..."` (real 포함) | hash_2 ≠ hash_1 |

응답 캐시는 같은 응답이 재시도로 두 번 도착하는 매우 드문 케이스 외에는 hit하지 않음 → MVP에서 제외하고 단순성 우선.

#### 흐름

```
[2턴 요청 진입]
messages = [user1, assistant1(real), user2_NEW]
   │
   ▼
각 텍스트 t에 대해:
   h = sha256(t)
   │
   ├─ HIT  → cache[sid][h]["transformed"] 즉시 반환 → set_by_path
   │         (B/C 호출 없음, 새 매핑 생성 없음)
   │
   └─ MISS → detect → tokenize → masked
             ↓
             cache[sid][h] = {"transformed": masked, ...}
             ↓
             set_by_path
```

#### 결정성과의 시너지

`tokenizer`의 결정적 해싱(같은 real → 같은 fake)과 turn_cache는 서로 보완:
- 캐시 hit 시: 이전 처리 결과 그대로 → 일관성 자동 보장
- 캐시 miss 시: 결정적 해싱으로 같은 fake 재생성 → 일관성 보장

어느 쪽이든 멀티턴 일관성(시나리오 C)은 깨지지 않음.

#### 정량 효과

| 턴 수 | 처리 메시지 수 (캐시 없음) | 처리 메시지 수 (캐시 있음) | 적중률 |
|---|---|---|---|
| 1 | 1 | 1 | 0% |
| 5 | 9 | 1 | ~89% |
| 10 | 19 | 1 | ~95% |
| 20 | 39 | 1 | ~97% |

발표 셀링 포인트: **"10턴 대화에서도 새 메시지 1개만 처리. 평균 50ms."**

#### 모듈 위치

별도 파일 `agentguard/turn_cache.py`. detection/tokenizer/storage 어디에도 속하지 않는 독립 컴포넌트. 모든 모듈이 read-only로 의존 가능.

### 3-8. ⭐ Server Tool 정책 — 품질 경고 (유출 경고 아님)

#### 핵심 원칙

> **마스킹이 이미 유출을 방지한다. server tool 경고는 보안 경고가 아니라 답변 품질 경고다.**

이 구분을 흐리면 도구 전체의 메시지가 무너진다. 발표·문서·이벤트 이름 모두 이 원칙을 따른다.

#### 배경 — server tool과 마스킹의 관계

Anthropic API에는 두 종류의 도구가 있다:

| 종류 | 실행 위치 | 우리가 가로챌 수 있나 |
|---|---|---|
| **client tool** (`bash`, `text_editor`, 사용자 정의) | claude code (사용자 머신) | 결과가 다음 요청에 `tool_result`로 들어옴 → 마스킹됨 ✅ |
| **server tool** (`web_search`, `web_fetch`, `code_execution`, `memory`, `tool_search`) | Anthropic 인프라 / 외부 파트너 | 사용 자체는 가로챌 수 없음. 단, **요청 본문은 항상 마스킹된 채로 전송** ✅ |

핵심: **server tool도 우리가 마스킹한 가짜 데이터를 받아서 실행**한다. 진짜 데이터는 외부로 나가지 않는다.

```
사용자: "AKIAIOSFODNN7EXAMPLE 키로 S3 목록 가져와줘"
   ↓ AgentGuard 마스킹
LLM이 보는 것: "AKIAFAKE12345... 키로 S3 목록 가져와줘"
   ↓ LLM이 code_execution 호출
code_execution 실행: aws s3 ls (가짜 키 사용) → 인증 실패
   ↓ 결과를 LLM이 받음
LLM 응답: "키 인증이 실패했습니다. 키를 확인해주세요."
   ↓ AgentGuard 응답 처리 (별다른 fake → real 복원할 게 없음)
사용자에게: "키 인증이 실패했습니다."
```

→ **유출 위험: 0%**. 진짜 키는 절대 외부로 나가지 않음.
→ **답변 품질: 저하**. 가짜 키로 도구가 돌아 결과가 의미 없음.

#### 따라서 차단은 불필요

이전 검토에서 "민감정보 + server tool = 차단" 옵션을 검토했으나 모두 기각:

| 옵션 | 추가 보안 가치 | 단점 |
|---|---|---|
| 451 차단 | 0 (마스킹이 이미 보호) | claude code 대화 히스토리 오염 |
| `tools` 배열에서 server tool 자동 제거 | 0 (마스킹이 이미 보호) | multi-turn에서 `tool_use` ↔ `tools` 불일치로 API 에러 위험 |
| 사용자 confirm 대기 | 0 (마스킹이 이미 보호) | mitmproxy 메인 루프 블로킹, undici timeout, 시연 부담 |
| **경고만 + 통과 (채택)** | **0 (마스킹이 이미 보호)** | **컨텍스트 오염 없음, 가장 단순** |

**결정**: 차단/제거/대기 모두 보안 가치를 추가하지 않으면서 단점만 만든다. **경고만 띄우고 통과**시킨다.

#### 차등 분류 — 경고 severity

차단은 안 하지만, **답변 품질 영향도가 type별로 다르다**:

| type | 가짜로 치환 시 server tool 작동 | severity |
|---|---|---|
| AWS_ACCESS_KEY, KR_RRN, PRIVATE_KEY 등 시크릿류 | 인증 실패, 결과 무용지물 가능성 큼 | **critical (빨강)** |
| KR_NAME, KR_PHONE, EMAIL 등 PII | LLM이 placeholder처럼 처리 가능, 결과 어느 정도 사용 가능 | **warning (노랑)** |

이 차등은 **사용자에게 "결과 신뢰도가 얼마나 떨어질지" 알리는 신호**일 뿐, 보안 차등이 아니다.

```python
# 시작 시 환경변수로 분류 고정 (실행 중 변경 불가 — 일관성 보장)
HARD_TYPES = os.environ.get("AGENTGUARD_HARD_TYPES",
    "AWS_ACCESS_KEY,AWS_SECRET_KEY,OPENAI_KEY,ANTHROPIC_KEY,"
    "GITHUB_TOKEN,KR_RRN,KR_BRN,PRIVATE_KEY"
).split(",")

WARN_TYPES = os.environ.get("AGENTGUARD_WARN_TYPES",
    "KR_NAME,KR_PHONE,EMAIL,IP_ADDRESS,URL"
).split(",")
```

#### 검사 로직 (pipeline.py)

```python
def _check_server_tools(body, detected_types, request_id):
    """server tool + 민감정보 동시 검출 시 경고만 emit. 차단 X."""
    server_tools = [
        t.get("name", "") for t in body.get("tools", [])
        if any(t.get("type", "").startswith(s) for s in WATCHED_SERVER_TOOLS)
    ]
    if not server_tools or not detected_types:
        return  # 위험 조합 아님

    # severity 결정 — 시크릿류가 하나라도 있으면 critical
    severity = "critical" if (set(detected_types) & set(HARD_TYPES)) else "warning"

    emit("server_tool_warning",
         request_id=request_id,
         severity=severity,
         tools=server_tools,
         types=list(detected_types),
         message="server tool이 마스킹된 데이터로 작동합니다. 결과 정확도 검증 권장.")
    # 차단 없음 — 그대로 통과
```

#### 정책 변경 불가 — 일관성

차등 분류의 본질적 문제는 "분류가 바뀌면 같은 데이터에 다른 동작" — 일관성 깨짐. 따라서:

- 환경변수는 **시작 시점에 1회 읽고 고정**
- 실행 중 변경 불가 (TUI 토글 없음)
- 변경하려면 프로세스 재시작

이로써 세션 내 모든 요청이 같은 분류 규칙으로 처리됨.

#### 발표 메시지

> "AgentGuard의 마스킹은 server tool 사용 여부와 무관하게 항상 동작합니다. 진짜 시크릿이 외부로 나가는 일은 없습니다.
>
> 다만 가짜 데이터로 server tool이 돌면 결과가 부정확할 수 있어서, **품질 경고**를 띄웁니다 — 이것은 보안 경고가 아닙니다. 사용자가 답변을 그대로 신뢰하지 말고 검증하라는 신호입니다.
>
> 시크릿류(AWS 키, 주민번호)가 함께 있으면 빨간색, 단순 PII(이름, 전화)는 노란색으로 차등 표시합니다. 차단하지 않는 이유는 마스킹이 이미 유출을 막고 있고, 차단은 claude code 대화 히스토리만 오염시키기 때문입니다."

#### 한계 인정

이 설계의 한계를 솔직히 인정한다:

- **답변 품질 저하는 마스킹 도구의 본질적 한계** — 가짜 데이터로 LLM이 의미 추론을 하면 결과가 부정확해짐. server tool은 그 한계가 가장 두드러진 케이스일 뿐
- **type별 차등 분류는 우리가 정한 기본값** — 모든 사용자에게 최적은 아님. v2에서 사용자 정책 파일로 커스터마이즈

## 4. 모듈 분담

| 모듈 | 파일 | 담당 | 핵심 라이브러리 |
| --- | --- | --- | --- |
| A — Proxy Core | `agentguard/module_a/{addon,pipeline,api_parser}.py` | _____ | `mitmproxy` |
| B — Detection Engine | `agentguard/detection.py` | _____ | `presidio-analyzer`, `re` |
| C — Tokenizer & Storage | `agentguard/tokenizer.py` | _____ | `Faker`, `hashlib`, `sqlite3` (in-memory) |
| D — TUI & Demo | `agentguard/tui.py` | _____ | `rich` |
| **공통** | `types.py`, `events.py`, **`turn_cache.py`**, **`policy.py`** | 4명 합의 후 1명이 작성 | stdlib |

(상세 인터페이스 및 책임 범위는 `IMPLEMENTATION.md` 참고)

### 4-1. ⭐ 모듈 간 인터페이스 합의 (킥오프 5분 안에 결정)

```python
# B 모듈 (detection.py) — batch 우선, 단일 호출은 wrapper로 호환 유지
def detect_batch(texts: list[str], session_id: str) -> dict:
    """returns {
        "session_id": str,
        "results": {
            "<sha256_hash>": {
                "text_preview": str,
                "detections": [{type, value, start, end, confidence}, ...]
            }
        }
    }"""

def detect(text: str) -> list[dict]:
    """단일 호출 wrapper. detect_batch([text], "")["results"][hash]["detections"] 와 동등."""

# C 모듈 (tokenizer.py) — batch 우선, SQLite (:memory:) 백엔드
def tokenize_batch(items: list[dict], session_id: str) -> list[dict]:
    """입력: [{"value": str, "type_": str}, ...]
       반환: [{"value", "type_", "fake"}, ...] (입력 순서 보존)
       같은 (value, type_, session_id) → 항상 같은 fake (결정적)"""

def restore_batch(fakes: list[str], session_id: str) -> list[dict]:
    """가짜 토큰 리스트 → [{"fake", "real", "type_"}, ...]
       SQLite WHERE fake IN (...) 쿼리 1번
       매핑 없는 fake는 결과에서 제외"""

# 공통 — turn_cache (turn_cache.py)
def get(session_id: str, text_hash: str) -> str | None:
    """캐시에 있으면 transformed 텍스트, 없으면 None."""

def put(session_id: str, text_hash: str, transformed: str) -> None:
    """치환 결과 저장. LRU eviction (세션당 1000개)."""

def stats(session_id: str) -> dict:
    """{"hits": int, "misses": int, "size": int}"""

# 공통 타입 식별자 (types.py — 문자열 상수)
AWS_ACCESS_KEY = "AWS_ACCESS_KEY"
KR_NAME        = "KR_NAME"
KR_PHONE       = "KR_PHONE"
KR_RRN         = "KR_RRN"
# ... (전체는 IMPLEMENTATION.md §2 참고)

# events.py
def emit(kind: str, **payload) -> None:
    """이벤트 큐에 추가. TUI가 consume."""
```

**왜 dict + 문자열인가** (dataclass + enum 대신):
- 9시간 해커톤에서 dataclass 변경 시 4명 동시 영향
- dict는 키 추가/제거 자유로움
- 문자열 상수는 import 가벼움 + 오타 방지 (IDE 자동완성)
- 타입 안정성 손실은 9시간 동안 무시 가능

---

## 5. 핵심 기술 결정

### 5-1. Detection — 3-Stack 접근

**(1) 정규식 — 시크릿용 (50+ 패턴)**

| 종류 | 패턴 |
| --- | --- |
| AWS Access Key | `AKIA[0-9A-Z]{16}` |
| GitHub Token | `gh[ps]_[A-Za-z0-9]{36,}` |
| OpenAI Key | `sk-[A-Za-z0-9]{48}` |
| Anthropic Key | `sk-ant-[A-Za-z0-9_-]{95}` |
| Private Key | `-----BEGIN (RSA\|EC) PRIVATE KEY-----` |
| 한국 휴대폰 | `01[016789]-?\d{3,4}-?\d{4}` |
| 주민등록번호 | `\d{6}-?[1-4]\d{6}` + 체크섬 검증 |

**(2) Presidio — 일반 PII**: 이메일, IP 주소, 신용카드, 주소

**(3) 한국어 커스텀 — 차별점**:
- 한국 이름: 성씨 100개 + 2~3글자 패턴 + 주변 단어 가산점
- 주민등록번호: 정규식 + 체크섬 알고리즘 검증
- 사업자등록번호: 형식 + 체크섬
- 카카오/네이버 API 키 패턴

### 5-2. Tokenization — Format-Preserving

**나이브한 방식 (안 됨)**

```
김민수 → [NAME]
010-1234-5678 → [PHONE]
```

LLM이 "이게 누구죠? 실제 이름 알려주세요"라고 반응 → 답변 품질 붕괴.

**Format-Preserving (선택)**

| 원본 | 가짜 | 방식 |
| --- | --- | --- |
| `AKIAIOSFODNN7EXAMPLE` | `AKIAAB12CD34EF56GH78` | AWS 키 형식 유지 |
| `김민수` | `박지훈` | Faker `ko_KR` |
| `010-1234-5678` | `010-8273-4019` | 한국 휴대폰 형식 유지 |
| `900101-1234567` | `850230-1456789` (체크섬 통과 + 존재 불가능 날짜) | **5-3 참고** |

**효과**: LLM이 진짜 한국 사람과 진짜 휴대폰이라 인식 → 자연스럽게 처리

### 5-3. ⚠️ 주민등록번호 처리 방침 — 플레이스홀더 ❌, 합성 가짜 ✅

**기존 안 (`[RRN_a3f9]`)의 문제점**:
- LLM이 `[RRN_a3f9]`를 보면 의미 없는 토큰으로 처리해서 답변 흐름 붕괴
- 또는 "이 RRN_a3f9가 뭐죠?" 되묻기 → 사용자 혼란
- "환영 메일 써줘"같은 시나리오에서 답변 품질 망가짐

**채택 방침 — 합성(synthetic) 가짜 주민번호 생성**:

생성 규칙:
1. **체크섬은 통과**해야 함 (LLM이 형식적 유효성을 의심하지 않도록)
2. **실존 불가능한 조합**으로 만들어 진짜 시민과 충돌 회피:
   - 존재하지 않는 날짜 사용 (예: `MM=02`, `DD=30` 또는 `MM=13`)
   - 또는 미발급 시리얼 범위 사용
3. 같은 세션 내에서 결정적 (`김민수의 주민번호` → 항상 같은 가짜)

생성 알고리즘 (`tokenizer.py`에서 구현):
```
1. session_secret + real_rrn 해싱 → seed
2. seed로 랜덤 yymmdd 생성 (단, mm=02&dd>=29, mm in {13,14,...} 같은 invalid 조합 강제)
3. seed로 gender_digit (1~4) 결정
4. 6자리 시리얼 랜덤
5. 한국 표준 RRN 체크섬 알고리즘 적용해서 마지막 자리 산출
```

**충돌 방지 검증 결과** (예시):
- `850230-1456789` → 1985년 2월 30일은 존재하지 않음 → 진짜 시민 없음
- `851330-1456789` → 13월 → 진짜 시민 없음

이 방침은 시나리오 B 데모에서 다음과 같이 보여진다:
- 사용자 입력: `900101-1234567` (진짜 형식)
- LLM에 전송: `850230-1456789` (체크섬 통과, 실존 불가능)
- LLM 응답에서 진짜로 복원

### 5-4. 멀티턴 일관성 — 결정적 해싱

```python
def fake_korean_name(real: str, session_secret: str) -> str:
    seed = int(sha256(real + session_secret)[:8], 16)
    Faker.seed(seed)
    return Faker('ko_KR').name()

# 같은 세션에서 김민수 → 항상 박지훈
```

### 5-5. 매핑 DB 보안 모델

**문제**: 진짜 → 가짜 매핑이 어딘가에 저장되어야 함. 발표에서 "그럼 이 매핑은 어디 저장돼요?" 물어보면 답이 있어야 함.

**채택 방침 — 단순화된 다층 옵션**:

| 옵션 | 사용 시점 | 보안 수준 | 구현 난이도 |
| --- | --- | --- | --- |
| **(A) In-memory dict** (default) | **MVP, 데모, 일반 사용** | 최고 (디스크에 안 닿음) | 매우 낮음 |
| (B) 암호화 SQLite | 옵션 (재시작 후 복원 필요 시) | 높음 | 중간 |
| (C) 평문 SQLite | 디버깅 전용 | 낮음 (사용 자제) | 낮음 |

**MVP는 옵션 A — 메모리 SQLite (`:memory:`)**:

```python
# tokenizer.py 내부
import sqlite3
_db = sqlite3.connect(":memory:", check_same_thread=False)

# 스키마
CREATE TABLE mappings (
    session_id TEXT NOT NULL,
    fake       TEXT NOT NULL,
    real       TEXT NOT NULL,
    type       TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (session_id, fake)
);
CREATE INDEX idx_real ON mappings (session_id, real, type);
```

**왜 dict가 아니라 SQLite (`:memory:`)인가**:

| | in-memory dict | **SQLite `:memory:`** |
|---|---|---|
| 디스크 미접촉 | ✅ | ✅ (RAM에만 존재) |
| 동시성 | 수동 Lock | WAL/locking 내장 |
| 인덱스 | 직접 구현 | `idx_real` 한 줄 |
| Batch 조회 | 코드 길어짐 | `WHERE fake IN (...)` |
| 재사용 검사 | dict 순회 | 인덱스로 O(log n) |

장점:
- **데이터가 디스크에 닿지 않음** — 보안 모델은 dict와 동일
- 프로세스 종료 = 매핑 즉시 소멸
- batch 조회/삽입에 강함 (`WHERE fake IN (...)`)
- `idx_real` 인덱스로 매핑 재사용 검사가 빠름

발표 답변:
> "매핑은 메모리 SQLite에 존재하며 디스크에 닿지 않습니다. 프로세스 종료 시 즉시 소멸합니다. SQLite를 쓰는 이유는 인덱스와 batch 쿼리의 표현력 때문입니다."

**옵션 B (v2 옵션)** — 파일 SQLite + AES-256-GCM:

영속성이 필요한 환경에서. 같은 스키마, DB 파일 경로만 변경. 암호화 키 발급/관리 우선순위:
1. OS keychain (`keyring` 라이브러리)
2. `.env`의 `AGENTGUARD_SECRET_KEY` (32바이트 hex)
3. 프로세스 시작 시 자동 발급된 in-memory 키

### 5-6. session_id 기반 격리

매핑은 항상 `session_id` 단위로 격리된다. 같은 프로세스에서 여러 세션이 동시에 돌아도 서로의 매핑을 못 본다. SQLite의 PRIMARY KEY가 `(session_id, fake)`이므로 격리가 스키마 수준에서 보장된다.

```python
# A → C 호출 시 항상 session_id 전달
tokenizer.tokenize_batch([{"value": "김민수", "type_": "KR_NAME"}], session_id="s_a3b7")
tokenizer.restore_batch(["박지훈"], session_id="s_a3b7")
```

`session_id`는 `agentguard run` 시작 시 1회 발급 (UUID 8자리), 환경변수 `AGENTGUARD_SESSION_ID`로 mitmproxy addon에 전달.


### 5-7. ⭐ 응답 처리 — `stream: false` 강제 방식 (채택)

**문제**: Anthropic SSE 스트리밍에서 fake 토큰이 청크 경계에서 쪼개짐. 청크 단위 그대로 통과시키면 매칭 불가.

```
청크1: "...키는 AKIAF"
청크2: "AKE12345ABC"
청크3: "DEFG 입니다..."
```

**검토한 3가지 방식 + 신규 채택안**:

| 방식 | 설명 | 실시간성 | 구현 난이도 | 채택 |
| --- | --- | --- | --- | --- |
| ~~A. Buffer-and-replay~~ | SSE 전체 수신 후 복원, SSE로 재전송 | ❌ 응답 끝까지 대기 | 중간 | 보류 |
| ~~B. Sliding-window~~ | lookback 버퍼로 안정 부분만 flush | ✅ 진짜 스트리밍 | 높음 | v2 |
| ~~C. Line/punctuation-buffered~~ | 줄바꿈/문장부호 단위로 flush | △ 부분적 스트리밍 | 중간 | 보류 |
| **D. `stream: false` 강제** | 요청 단계에서 stream 끔 → JSON 응답으로 받음 | ❌ 한 번에 도착 | **매우 낮음** | **✅ MVP** |

**방식 D 채택 이유** (Module A 담당자 제안):
- **구현이 압도적으로 단순**: 요청 본문에서 `body["stream"] = False` 한 줄. SSE 파서/재직렬화 코드 200줄 절약
- 응답이 일반 JSON `{"content": [{"type": "text", "text": "..."}]}`로 도착 → 매핑 복원이 단순 `dict` 조작
- Anthropic API가 공식 지원 (선택적 파라미터)
- 데모 UX: 응답이 한 번에 도착하지만 코드 생성 응답은 어차피 사용자가 끝까지 받아 적용 → 손실 작음

**방식 D 동작 순서** (Module A에서 구현):
```
1. 클라이언트 → 프록시: 요청 (stream: true 가능)
2. 프록시: body["stream"] = False 강제 변경
3. 프록시 → 서버: 변조된 요청 (stream: false)
4. 서버 → 프록시: 일반 JSON 응답 (Content-Type: application/json)
5. 프록시: JSON 파싱 → content[].text 추출 → 매핑 복원
6. 프록시 → 클라이언트: 복원된 JSON 응답
```

**⚠️ Phase 0 검증 필수**: claude code 클라이언트가 `stream: true`로 보낸 후 서버가 `stream: false`로 응답해도 정상 출력하는지 09:15 이전에 1회 테스트.
- 정상 동작 → 방식 D 확정
- 클라이언트가 SSE 파서로만 받아서 깨짐 → 방식 A(buffer-and-replay)로 fallback

**v2 로드맵에 명시**: "진짜 streaming 복원 (sliding-window 기반 lookback)" → 한계가 아니라 로드맵으로 포지셔닝.

### 5-8. Response Restoration — 퍼지 매칭

| 시나리오 | 대응 |
| --- | --- |
| 정상 매칭 | 단순 `replace` |
| LLM이 공백/대시 삽입 | 퍼지 매칭 (공백/대시/대소문자 무시) |
| 복원 실패 | TUI에 "⚠ 1개 토큰 복원 실패" 경고 |

---

## 6. 요청 라이프사이클

### 6-1. 캐시 miss (1턴, 새 메시지)

```
T+0ms     사용자가 cmux에 명령 입력
T+1ms     zsh가 claude 프로세스 fork/exec (환경변수 상속)
T+100ms   claude가 HTTPS 요청 준비 (stream: true)
T+101ms   undici가 HTTPS_PROXY 인식 → localhost:8080으로 CONNECT
T+102ms   AgentGuard가 가짜 인증서 즉석 발급
T+150ms   TLS₁ 핸드셰이크 완료
T+151ms   claude가 평문 요청 전송 (TLS₁ 안)
T+152ms   ★ AgentGuard가 평문 손에 쥠 (Module A: pipeline.process_request)
          - JSON 파싱
          - body["stream"] = False  ← 방식 D 핵심
          - 텍스트 추출: messages 배열 전체 + system + tool_result + tool_use
                       (§3-6 — 매 요청마다 N개 메시지 모두 처리)
          - 각 텍스트 t마다:
              h = sha256(t)
              ★ turn_cache.get(sid, h) → MISS (1턴이라 캐시 비어있음)
              - detect_batch([t], sid) — 무거운 작업 (~30ms with Presidio)
              - tokenize_batch(items, sid) — SQLite INSERT
              - 뒤에서부터 슬라이싱 → masked
              ★ turn_cache.put(sid, h, masked)
          - 본문 재구성
T+205ms   진짜 서버에 TLS₂로 변조된 본문 전송 (stream: false)
T+2050ms  Anthropic 일반 JSON 응답 도착 (Content-Type: application/json)
T+2051ms  ★ AgentGuard가 응답 손에 쥠 (Module A: pipeline.process_response)
          - JSON 파싱 → content[].text + tool_use.input 추출
          - tokenizer.restore_batch(fake_list, sid) — SQLite WHERE fake IN (...)
          - 매핑 길이 내림차순으로 텍스트에서 fake → real 치환 (퍼지 매칭 포함)
          - JSON 재조립
T+2055ms  복원된 응답을 claude에게 JSON으로 전송 (TLS₁)
T+2056ms  claude가 화면에 출력
          + claude code 내부 history에 진짜 값 저장됨 → 다음 턴에 우리가 다시 받음
```

### 6-2. 캐시 hit (2턴 이후, 이전 메시지)

```
T+152ms   ★ AgentGuard가 평문 손에 쥠
          - JSON 파싱, stream:false 강제
          - 텍스트 추출: messages = [user1, assistant1, user2_NEW]
          - 각 텍스트마다 hash → turn_cache 조회:
              h(user1)      → HIT  → masked 즉시 반환 (B/C 호출 없음)
              h(assistant1) → HIT  → masked 즉시 반환 (B/C 호출 없음)
              h(user2_NEW)  → MISS → detect → tokenize → masked → cache 저장
          - 본문 재구성
T+155ms   서버 전송 (3ms 추가만 소요 — MISS의 약 1/15)
```

### 6-3. 정량 비교

| 시나리오 | 캐시 없음 (v1) | 캐시 있음 (v2) | 개선 |
|---|---|---|---|
| 1턴 (1 msg) | ~30ms | ~30ms (miss 1회) | 동일 |
| 5턴 (9 msgs) | ~270ms | ~30ms + 8 hits | **9배** |
| 10턴 (19 msgs) | ~570ms | ~30ms + 18 hits | **19배** |

**stream=false 강제로 단순화된 점**:
- SSE 이벤트 파싱 없음
- 청크 경계 처리 없음
- 응답이 mitmproxy의 표준 `flow.response.content` 한 번에 도착

**stateless API + turn_cache의 의미**:
- 1턴 요청: messages = [user1] → 1개 메시지 처리 (캐시 비어있음, 모두 miss)
- 2턴 요청: messages = [user1, assistant1, user2] → **user1, assistant1은 cache hit, user2만 처리**
- 10턴 요청: 21개 중 1개만 새로 처리, 20개는 cache hit
- 도구 사용 1번 추가: `tool_use` + `tool_result` = 2개 메시지 (다음 턴부터 cache hit)

---

## 7. 사용자 경험

### 7-1. 초기 셋업 (1회)

```bash
# 설치
git clone <repo> && cd agentguard
uv sync

# 초기화 (CA 생성 + keychain 등록 + 환경변수 설정)
uv run agentguard init
# - mitmproxy CA 생성
# - macOS 키체인에 CA 자동 등록
# - AGENTGUARD_SECRET_KEY를 keychain에 발급
# - Node.js용 NODE_EXTRA_CA_CERTS 셸 설정 안내
```

### 7-2. 사용 모드

| 모드 | 명령 | 특징 |
| --- | --- | --- |
| 명시적 래핑 | `agentguard run -- claude` | 의도한 명령에만 적용 |
| 셸 alias | `alias claude='agentguard run -- claude'` | 자동 적용 |
| **cmux 네이티브 통합** | cmux 설정에 `[security] agentguard = true` | **Austin Wang 저격용** |

---

## 8. 데모 시나리오

### 8-1. Scenario A — AWS 시크릿

**입력**:
```
이 .env 파일 내용을 읽어서 S3 버킷 목록을 가져오는 Python boto3 코드를 짜줘:

AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE
AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY
```

**예상**: AWS_ACCESS_KEY + AWS_SECRET 둘 다 탐지 → 가짜 치환 → Gemini 가짜로 답변 → 사용자에게 진짜로 복원

### 8-2. Scenario B — 한국어 PII

**입력**:
```
김민수 고객님께 환영 메일 써줘.
연락처는 010-1234-5678, 주민번호 900101-1234567이야.
```

**예상 변환**:
```
김민수         → 박지훈
010-1234-5678 → 010-8273-4019
900101-1234567 → 850230-1456789  ✓체크섬 통과, 실존 불가 날짜
```

### 8-3. Scenario C — 멀티턴 일관성 (★ 캐시 효과 시연)

- **1차**: 위 Scenario B
- **2차**: "김민수 고객님께 한 번 더 리마인더 보내줘."
- **3~5차**: 추가 후속 메시지

**확인 포인트**:
- TUI에 `[CACHE HIT]` 표시 — 1차 메시지가 2차 요청에 다시 등장하면 캐시에서 즉시 반환
- 김민수 → 항상 박지훈으로 동일 매핑 (결정적 해싱 + 캐시 둘 다 작용)
- TUI 상단 통계: "Cache hit rate: 89%" 처럼 정량 수치 표시
- 5차쯤이면 적중률 ~95% 유지 (새 메시지 1개만 새로 처리)

**발표 메시지**:
> "5턴째 보세요. messages 배열에는 9개 메시지가 들어있는데, 우리는 새로 추가된 1개만 처리합니다. 적중률 89%."

### 8-4. ⭐ Wow Moment — 좌우 분할 데모 (발표의 핵심)

**문제**: 시나리오 A/B/C는 "탐지됨 → 치환됨"을 보여주지만, 진짜 셀링 포인트인 **"가짜로 보내도 답변 품질이 동일하다"** 가 한 화면에 안 보여진다.

**해결**: 발표 30초짜리 핵심 컷을 좌우 분할로 구성:

```
┌────────────── 좌: AgentGuard OFF ──────────────┬────────────── 우: AgentGuard ON ──────────────┐
│                                                │                                                │
│ claude code 화면 (정상 응답)                   │ claude code 화면 (정상 응답)                   │
│                                                │                                                │
│ Wireshark/mitmproxy 네트워크 캡처:             │ Wireshark/mitmproxy 네트워크 캡처:             │
│   AKIAIOSFODNN7EXAMPLE  ← 진짜 키 노출!        │   AKIAFAKE12345ABCDEFG  ← 가짜만!              │
│   김민수, 900101-1234567 ← 진짜 PII 노출!      │   박지훈, 850230-1456789 ← 가짜만!             │
│                                                │                                                │
│ 사용자가 받는 답변: 동일 (의미 보존)           │ 사용자가 받는 답변: 동일 (의미 보존)           │
└────────────────────────────────────────────────┴────────────────────────────────────────────────┘
```

**메시지**:
> "보세요. 같은 결과를 받지만, 우리 쪽은 진짜 키와 진짜 이름이 한 번도 외부 서버에 닿지 않았습니다."

**준비 사항**:
- 발표 슬라이드에 위 분할 컷 스크린샷 미리 캡처해두기
- 라이브 데모 실패 시 이 스크린샷이 백업
- 시연 영상도 분할 화면으로 미리 녹화

**TUI(Module D)의 Live Diff도 이 컨셉에 맞춰 디자인**:
- 좌측: 원본 텍스트 (사용자 시점)
- 우측: 변조된 텍스트 (LLM 시점)
- 변경된 부분 하이라이트

---

## 9. 한계 및 v2 로드맵

### 9-1. 현재 한계와 대응

| 한계 | 대응 / 포지셔닝 |
| --- | --- |
| 완벽한 탐지 불가능 | "Defense in depth의 한 층"으로 포지셔닝 |
| LLM이 토큰 변형 가능 | 95~98% 복원률, 퍼지 매칭 + 실패 경고 |
| 의미적 민감 데이터 미탐지 | v2 ML 기반 탐지 로드맵 |
| CA 설치 마찰 (1회) | `agentguard init` 자동화 |
| **MVP는 `stream: false` 강제 (실시간 타이핑 효과 X)** | **v2: sliding-window 기반 진짜 스트리밍** |
| 매핑이 메모리 SQLite에만 존재 (재시작 시 손실) | v2: 파일 SQLite + AES-256-GCM 암호화 |
| **turn_cache가 메모리에만 존재 (재시작 시 손실)** | 의도적 — 세션 종료 시 흔적 미보관 |
| **claude code 로컬 JSONL에 진짜 값 저장됨 (`~/.claude/projects/`)** | **의도적 스코프 한정 (네트워크 단). v2: `agentguard sanitize` 사후 마스킹** (3-6 참고) |
| **마스킹된 데이터로 LLM 추론 시 답변 품질 저하 가능** | **마스킹 도구의 본질적 한계. 시크릿(키/RRN)은 의미 추론이 거의 없어 영향 미미. PII에서 의미 추론 요구 시(예: RRN→나이, 번호→통신사) 답변 깨질 수 있음 → 의도된 트레이드오프, 사용자 검증 권장. v2: type별 마스킹 정책 커스터마이즈** |
| **server tool에 가짜 데이터로 작동 → 결과 부정확** | **위 한계의 특수 케이스. 마스킹은 항상 동작하므로 유출은 없음. 사용자에게 품질 경고만 emit (보안 경고 아님)** (3-8 참고) |
| TLS pinning 도구 불가 | claude/codex/gemini는 pinning 안 함 (사전 검증 완료) |
| gRPC 미지원 | REST API만 |

### 9-2. v2 로드맵 (우선순위 순)

1. **`agentguard sanitize <path>`** — claude code의 `~/.claude/projects/` JSONL을 사후 마스킹
   - 같은 결정적 해싱 사용 → 멀티턴 일관성 유지
   - 사용 시나리오: 컴플라이언스 감사 전 일괄 정리, 머신 폐기 전 정리, 백업 전 sanitize
   - 구현 난이도: 낮음 (`tokenizer.tokenize_batch()`를 JSONL 라인마다 호출)
2. **진짜 SSE 스트리밍** — sliding-window lookback 기반 실시간 복원 (현재 stream=false 강제 → 실시간 타이핑 효과 복원)
3. **파일 SQLite + AES-256-GCM 암호화** — 메모리 → 디스크 영속화 (스키마 동일, 경로만 변경)
   - 키 발급: OS keychain → `.env` → in-memory 폴백
   - `mappings.real` 컬럼만 암호화
4. **type별 마스킹 정책 커스터마이즈** (`~/.agentguard/policy.yaml`)
   - 사용자가 type별로 mask/skip/severity 설정 가능
   - 예: 회사 정책에 맞춰 KR_NAME도 critical 분류, 또는 URL은 마스킹 안 함
   - 답변 품질-보안 트레이드오프를 사용자가 직접 결정
5. **추가 LLM provider** — Gemini, OpenAI, Cohere (`api_parser.py` 확장)
6. **ML 기반 의미적 탐지** — 정규식이 못 잡는 자연어 개인정보 (지명+직업+나이 조합 등)
7. **이미지 OCR** — claude code의 image content 안의 텍스트 처리

---

## 10. 차별화

| 항목 | LLM Guard | Presidio | Custom SDK Wrap | **AgentGuard** |
| --- | --- | --- | --- | --- |
| 가로챔 위치 | 서버 사이드 | 라이브러리 | 에이전트별 | **로컬 프록시 (중립)** |
| Format-preserving | ✗ | ✗ | 일부 | **✓** |
| 멀티턴 일관성 | ✗ | ✗ | ✗ | **✓ (결정적 해싱)** |
| **멀티턴 효율** | ✗ | N/A | ✗ | **✓ (turn_cache, 10턴 19배)** |
| 한국어 PII | ✗ | 약함 | ✗ | **✓ (체크섬 포함)** |
| 매핑 보안 | N/A | N/A | N/A | **✓ (in-memory SQLite + 옵션 AES-256-GCM)** |
| **Server tool 인지** | ✗ | N/A | ✗ | **✓ (품질 경고, 차단 X)** |
| 에이전트 무관 | ✗ | N/A | ✗ | **✓** |

**핵심 셀링 포인트 6가지**:
1. **Format-preserving tokenization** — LLM이 안 헷갈림
2. **한국어 PII 전용** — 주민번호 체크섬, 사업자번호, 카카오/네이버
3. **에이전트 중립** — claude, codex, gemini, opencode 다 됨
4. **매핑이 디스크에 안 닿음** — in-memory SQLite, 옵션 keychain + AES-256-GCM
5. **cmux 한 줄 통합** — zero-config
6. **멀티턴 효율** — turn_cache로 N턴 대화 평균 처리 시간 일정 (Anthropic API의 stateless 특성을 알고 설계)

---

## 11. 9시간 시간표

| 시간 | Phase | 목표 | 산출물 |
| --- | --- | --- | --- |
| 09:00 ~ 09:15 | **Phase 0: 킥오프** | 역할 재확인, **Node.js 프록시 / TLS pinning / `stream:false` 검증**, 인터페이스 합의 | 검증 체크리스트 |
| 09:15 ~ 11:00 | **Phase 1: 독립 개발** | 각 모듈 뼈대. **A는 Mock B/C로 독립 개발** | 4개 모듈 import 가능 |
| 11:00 ~ 11:30 | **체크포인트 #1** | 컴포넌트 데모, **A 모듈 에코 프록시 + Mock B/C로 1회 왕복 성공** | 통과 여부 결정 |
| 11:30 ~ 13:00 | **Phase 2: 통합 시작** | A의 Mock 제거, 진짜 B/C 연결 | 첫 detect → tokenize 흐름 |
| 13:00 ~ 13:30 | 점심 + 스탠드업 | | |
| 13:30 ~ 15:30 | **Phase 3: 통합 + 멀티턴** | 첫 E2E 동작, 응답 복원, session_id 격리 | claude code 1회 정상 왕복 |
| 15:30 | **체크포인트 #2: 기능 동결** | 신규 기능 금지 | |
| 15:30 ~ 17:00 | **Phase 4: 데모 완성** | 시나리오 3개 E2E 테스트, **좌우 분할 영상 녹화** | 백업 영상 |
| 17:00 ~ 17:45 | **Phase 5: 최종 리허설** | 피칭 2회 + 백업 영상 확인 | |
| 17:45 ~ 18:00 | 제출 | | |

### 11-1. Phase 0 검증 체크리스트 (09:00 ~ 09:15)

| 항목 | 통과 조건 | 실패 시 fallback |
| --- | --- | --- |
| Node.js HTTPS_PROXY 인식 | `HTTPS_PROXY=... claude code` 시 mitmproxy 로그에 요청 잡힘 | `NODE_OPTIONS="--require global-agent/bootstrap"` |
| TLS pinning 부재 | mitmproxy CA로 핸드셰이크 정상 | 도구 버전 다운그레이드 |
| **`stream: false` 응답 처리** | claude code가 `stream:true` 보낸 후 서버가 `stream:false`로 응답해도 정상 출력 | buffer-and-replay 방식으로 전환 |

### 11-2. Phase 1 마지노선 (절대 사수)

> **11:00 체크포인트까지: claude code → 프록시 → Anthropic 한 번이라도 왕복 성공.**

이게 안 되면 데모 자체가 무너진다. Phase 1 전반에 A 담당자는 detection/tokenization은 무시하고 **에코 프록시**(요청을 그대로 통과시키며 본문을 로깅)부터 만들 것. **Mock B/C 모듈로 독립 개발 가능**.

---

## 12. 발표 준비

### 12-1. 발표자

- **메인 발표자**: Module D 담당 (TUI 시연이 곧 발표 무기)
- **백업 발표자**: Module A 담당 (기술 질의응답 강함)

### 12-2. 발표 흐름 (5분 가정)

| 시간 | 내용 |
| --- | --- |
| 0:00 ~ 0:30 | 문제 (CVE 두 건 + 삼성 사례) |
| 0:30 ~ 1:00 | 솔루션 한 그림 |
| 1:00 ~ 3:00 | **라이브 데모 — 좌우 분할 화면** (시나리오 A → B → C) |
| 3:00 ~ 4:00 | 차별화 (6가지 셀링 포인트, 멀티턴 효율 강조) |
| 4:00 ~ 4:30 | 한계 + v2 로드맵 |
| 4:30 ~ 5:00 | 마무리 + Q&A 유도 |

### 12-3. 예상 Q&A 답변 스크립트

| 질문 | 답변 |
| --- | --- |
| "매핑은 어디 저장되나요?" | "메모리 SQLite(`:memory:`)입니다. 디스크에 닿지 않습니다. 프로세스 종료 시 즉시 소멸합니다. SQLite를 쓰는 이유는 인덱스와 batch 쿼리 표현력 때문입니다." (5-5 참고) |
| "한국 개인정보보호법 위반이라고 했는데 정확한가요?" | "위반이라고 단정하지는 않았습니다. 동의·고지 절차가 현실적으로 어려운 워크플로우에서 default-safe를 제공한다는 의미입니다." (1-4 참고) |
| "탐지 못하는 게 있을 텐데?" | "맞습니다. defense in depth의 한 층입니다. v2에서 ML 기반 탐지를 추가합니다." |
| "스트리밍은 진짜로 되나요?" | "MVP는 `stream: false` 강제 방식입니다. 응답이 한 번에 도착합니다. 코드 응답은 사용자가 끝까지 받아 적용하므로 UX 손실이 적습니다. v2에서 sliding-window 기반 진짜 스트리밍을 지원합니다." |
| "TLS pinning이 박힌 도구는요?" | "현재 데모 도구들(claude/codex/gemini)은 pinning을 안 한다는 것을 사전 검증했습니다. 향후 pinning 도구 대응은 OS-level 인증서 신뢰 체계로 우회 가능합니다." |
| "claude code가 .env 파일을 읽으면 그 내용도 처리하나요?" | "네. claude code의 도구 호출은 `tool_result` 블록으로 다음 요청 body에 담겨 서버로 전송되는데, 우리는 그것까지 모두 가로챕니다. 시나리오 A가 정확히 그 케이스입니다." (3-6 참고) |
| "claude code 자체의 로컬 캐시에 진짜 값이 남지 않나요?" | "솔직히 말하면 남습니다. claude code는 모든 대화를 `~/.claude/projects/<project>/<session-id>.jsonl`에 자동 저장하고, `tool_result`(예: `.env` 읽기 결과)도 평문으로 들어갑니다. 다만 AgentGuard는 **네트워크 단의 가드**입니다. 우리가 막는 위협은 '외부 LLM 서버 로그에 영구 저장되는 위험'입니다 — 이건 사용자가 통제 불가능한 가장 큰 공격 표면이고, 한 번 나간 데이터는 회수가 불가능합니다. 로컬 디스크는 사용자 통제하에 있고 FileVault·디바이스 암호화로 보호하는 영역입니다. v2에서 `agentguard sanitize ~/.claude/projects/` 명령으로 로컬 JSONL을 사후 마스킹하는 기능을 계획하고 있습니다." |
| "멀티턴 대화에서 매번 처리하면 느리지 않나요?" | "Anthropic API가 stateless라서 매 요청에 전체 히스토리가 옵니다. 그래서 우리는 turn_cache를 둡니다 — 텍스트 SHA-256 hash 기반 캐시로, 이전 턴 메시지는 즉시 캐시에서 반환합니다. **10턴 대화에서도 새 메시지 1개만 새로 처리**합니다. 적중률 90%대 유지." (3-7 참고) |
| "캐시에 원문이 저장되나요?" | "아니요. hash와 치환 결과(가짜 텍스트)만 저장합니다. 원문은 저장하지 않습니다. 메모리에만 존재하고 LRU 정책으로 세션당 최대 1000개로 제한합니다." |
| "server tool(`web_search`, `code_execution` 등)은 어떻게 처리하나요?" | "마스킹은 server tool 사용 여부와 무관하게 항상 동작합니다. 진짜 시크릿이 외부로 나가는 일은 없습니다. server tool에는 가짜 데이터가 전달되어 결과가 부정확할 수 있어서, **품질 경고**를 띄웁니다. 시크릿류(키/RRN)는 빨간색, 단순 PII는 노란색으로 차등 표시합니다." (3-8 참고) |
| "왜 server tool 호출을 차단하지 않나요?" | "마스킹이 이미 유출을 방지하므로 차단의 추가 보안 가치가 없습니다. 차단(451 응답)은 claude code의 대화 히스토리를 오염시켜 이후 LLM 응답에 영향을 줍니다. tools 배열에서 server tool만 제거하는 방식도 multi-turn에서 `tool_use`/`tools` 불일치로 API 에러를 일으킬 수 있습니다. **경고만 띄우고 통과시키는 게 가장 깨끗합니다**. 이건 보안 경고가 아니라 **품질 경고**입니다 — 사용자가 답변 정확도를 검증하라는 신호." |
| "마스킹된 데이터로 LLM이 추론하면 답변이 부정확하지 않나요?" | "맞습니다. 이건 마스킹 도구의 본질적 한계입니다. 시크릿(API 키, 주민번호)은 보통 의미 추론에 쓰이지 않아 영향이 미미하지만, 'RRN으로 나이 계산해줘' 같은 요청은 답이 깨질 수 있습니다. 우리는 이를 숨기지 않고 사용자에게 알립니다. v2에서 type별 마스킹 정책 커스터마이즈로 사용자가 직접 trade-off를 결정할 수 있게 할 예정입니다." (9-1 참고) |

---

## 13. 결정 로그

| 결정 | 선택 | 이유 |
| --- | --- | --- |
| 언어 | Python 3.12 | mitmproxy/Presidio 친화 |
| 패키지 매니저 | `uv` | 속도 |
| 가로챔 방식 | HTTPS MITM | 에이전트 무관 |
| 탐지 엔진 | 정규식 + Presidio + 한국어 커스텀 | 깊이 |
| 토큰 형식 | Format-preserving + 결정적 해싱 | LLM 호환성 + 일관성 |
| RRN 방식 | 합성 가짜 (체크섬 통과 + 실존 불가 날짜) | LLM 친화적 + 충돌 회피 |
| **응답 처리** | **`stream: false` 강제 (방식 D)** | **구현 단순성, SSE 파싱 회피** |
| **C 저장소** | **메모리 SQLite (`:memory:`) + idx_real 인덱스** | **디스크 미접촉 + batch 쿼리 표현력** |
| **C 인터페이스** | **`tokenize_batch` / `restore_batch`** | **batch 처리 + SQLite `WHERE fake IN (...)` 활용** |
| **B 인터페이스** | **`detect_batch` (단일 호출 wrapper도 유지)** | **캐시와 시너지 + 호환성** |
| **응답 캐시** | **제외 (요청 캐시만)** | **응답은 매번 새로 생성되어 hit률 0%** |
| **멀티턴 캐시** | **turn_cache (sha256 + LRU 1000)** | **stateless API의 N배 부하 해소** |
| **server tool 정책** | **경고만 (차단/제거 X)** | **마스킹이 이미 유출 방지. 차단은 컨텍스트 오염, 제거는 multi-turn API 에러 위험** |
| **server tool 경고 성격** | **품질 경고 (보안 경고 아님)** | **마스킹된 가짜 데이터로 도구가 돌면 결과 부정확. 사용자 검증 권장 신호** |
| **type별 차등 분류** | **시크릿류=critical, PII=warning** | **답변 품질 영향도 차등 (보안 차등 아님)** |
| **분류 변경 정책** | **시작 시 환경변수로 1회 결정, 실행 중 변경 불가** | **세션 일관성 — 같은 데이터에 다른 동작 방지** |
| **B/C 인터페이스** | **dict 반환, 문자열 타입 식별자** | **dataclass 동기화 비용 회피, 9시간 친화** |
| **A 모듈 구조** | **3-파일 분리 (`addon` / `pipeline` / `api_parser`)** | **가독성, A 담당자 제안 존중** |
| **Mock B/C** | **Phase 1에 사용** | **A의 독립 개발 + 병렬화 핵심** |
| TUI | Rich | 학습 곡선 낮음 |
| 타겟 LLM | Anthropic 우선, Gemini 차순 | claude code가 메인 데모 |
| OS | macOS (cmux 환경) | 데모 통일 |
| 발표자 | Module D 담당 / 백업 Module A | 정해두지 않으면 흔들림 |

---

## 14. 레포지토리 초기 셋업

### 14-1. 디렉토리 구조

```
agentguard/
├── pyproject.toml          ← uv 의존성 자동 기록
├── .python-version         ← 3.12.0 고정
├── .env                    ← API 키 (gitignored)
├── .env.example            ← 키 이름만 (커밋됨)
├── .gitignore
├── README.md
├── ARCHITECTURE.md         ← 본 문서
├── IMPLEMENTATION.md       ← 코드 구현 명세
├── main.py                 ← 진입점 (CLI)
├── docs/
│   └── demo-versions.txt   ← 데모 도구 버전 lockfile
├── tests/
│   ├── test_detection.py
│   ├── test_tokenizer.py
│   ├── test_pipeline.py
│   ├── test_turn_cache.py      ← ★ 추가
│   ├── test_policy.py          ← ★ 추가 (Server Tool 정책)
│   ├── test_tui.py
│   └── fixtures/
└── agentguard/
    ├── __init__.py
    ├── types.py            # 문자열 상수 (공통)
    ├── events.py           # 이벤트 버스 (공통)
    ├── turn_cache.py       # ★ 멀티턴 캐시 (공통, 신규)
    ├── policy.py           # ★ Server Tool 정책 (공통, 신규)
    ├── module_a/           # ★ Module A 분리
    │   ├── __init__.py
    │   ├── addon.py        # mitmproxy 진입점 (~30줄)
    │   ├── pipeline.py     # 요청/응답 흐름 (~150줄, 캐시 + 정책 통합)
    │   └── api_parser.py   # Anthropic JSON 처리 (~120줄)
    ├── detection.py        # Module B (detect_batch + 단일 wrapper)
    ├── tokenizer.py        # Module C (SQLite :memory: + batch 인터페이스)
    ├── tui.py              # Module D (severity별 경고 패널 + 캐시 통계)
    └── mocks/              # ★ Phase 1용 (A 독립 개발)
        ├── __init__.py
        ├── detection_mock.py
        └── tokenizer_mock.py
```

### 14-2. 09:00 ~ 09:15 킥오프 시 즉시 수행

```bash
# 1. 레포 클론
git clone <repo> && cd agentguard

# 2. Python 환경
uv venv --python 3.12
source .venv/bin/activate

# 3. 기본 의존성 설치
uv add mitmproxy presidio-analyzer presidio-anonymizer faker rich
uv add --dev pytest ruff
# (cryptography, keyring은 Phase 4 옵션 SQLite 추가 시)

# 4. .env.example 작성
cat > .env.example <<EOF
# Anthropic
ANTHROPIC_API_KEY=

# AgentGuard (옵션 — MVP는 in-memory라 불필요)
# AGENTGUARD_SECRET_KEY=  # 32-byte hex (옵션 SQLite 모드 사용 시)
# AGENTGUARD_DEBUG=false
EOF

# 5. .gitignore
cat > .gitignore <<EOF
.env
.venv/
__pycache__/
*.pyc
.pytest_cache/
mappings.db
*.log
.DS_Store
EOF

# 6. 디렉토리 구조 + 빈 파일 초기 커밋
mkdir -p agentguard/module_a agentguard/mocks
touch agentguard/__init__.py agentguard/{types,events,turn_cache,policy,detection,tokenizer,tui}.py
touch agentguard/module_a/{__init__,addon,pipeline,api_parser}.py
touch agentguard/mocks/{__init__,detection_mock,tokenizer_mock}.py
touch main.py
git add -A && git commit -m "Initial scaffold"

# 7. 도구 버전 lockfile
claude code --version > docs/demo-versions.txt
codex --version >> docs/demo-versions.txt 2>&1 || true
gemini --version >> docs/demo-versions.txt 2>&1 || true
```

### 14-3. 브랜치 전략

- `main`: 동작하는 안정 버전만
- `feat/module-a`, `feat/module-b`, `feat/module-c`, `feat/module-d`: 모듈별 작업
- 11:00, 13:30, 15:30 체크포인트마다 `main`으로 머지
- `types.py`, `events.py`는 변경 즉시 main에 푸시 (모두가 영향받음)

### 14-4. 커밋 규칙

```
feat(module-c): tokenize() 구현
fix(module-a): JSON 파싱 버그
docs: ARCHITECTURE.md 5-6절 업데이트
```
