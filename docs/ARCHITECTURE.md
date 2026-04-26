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
V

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

| 도구        | 버전   | TLS pinning   | HTTPS_PROXY 인식 | 비고 |
| ----------- | ------ | ------------- | ---------------- | ---- |
| claude code | **\_** | ☐ 없음 ☐ 있음 | ☐ ☐              |      |
| codex       | **\_** | ☐ 없음 ☐ 있음 | ☐ ☐              |      |
| gemini      | **\_** | ☐ 없음 ☐ 있음 | ☐ ☐              |      |

**모든 데모 도구의 버전을 lockfile로 첨부할 것** (`docs/demo-versions.txt`).

### 3-4. 대안 비교

| 방식                  | 장점               | 단점                   |
| --------------------- | ------------------ | ---------------------- |
| **HTTPS MITM** (선택) | 에이전트 종류 무관 | CA 1회 설치 필요       |
| SDK 포크              | 마찰 없음          | 도구마다 별도 작업     |
| 서버 사이드 필터      | 마찰 없음          | LLM 회사가 만들어야 함 |

### 3-5. 컴포넌트 구조

```
[Module A: Proxy Core (module_a/)]
   ├─ addon.py       — mitmproxy 진입점 (~30줄)
   ├─ pipeline.py    — 요청/응답 흐름 조율 (~80줄)
   └─ api_parser.py  — Anthropic JSON 처리 (~100줄)
       │
       │ detect(text) → list[dict]
       ▼
[Module B: Detection (detection.py)]──> [{type, value, start, end, confidence}, ...]
       │
       │ tokenize(value, type, session_id) → str
       ▼
[Module C: Tokenizer (tokenizer.py)]──> 가짜 문자열 + 매핑 저장 (in-memory dict)
       │
       │ emit(kind, **payload)
       ▼
[Module D: TUI (tui.py)]
```

**핵심 책임 매트릭스**:

| 단계                               | 담당                        |
| ---------------------------------- | --------------------------- |
| TLS 핸드셰이크 / 복호화 / 재암호화 | mitmproxy                   |
| API 판별 (host/path 매칭)          | A                           |
| JSON 파싱 / 재조립                 | A                           |
| `stream: false` 강제               | A                           |
| 본문에서 텍스트 추출 / 경로 추적   | A                           |
| 민감정보 탐지                      | B                           |
| 가짜값 생성                        | C                           |
| 텍스트 치환 (요청)                 | A (B 결과 보고 A가 치환)    |
| 매핑 저장                          | C                           |
| 텍스트 복원 (응답)                 | C (매핑 보고 C가 직접 치환) |
| 이벤트 emit                        | A/B/C 모두                  |
| 화면 표시                          | D                           |

> **A가 직접 치환하고 C가 복원하는 비대칭 설계의 이유**: B와 C를 독립 개발 가능하게 하기 위함. C가 B를 직접 호출하면 C 담당자가 B 완성을 기다려야 함. 현재 방식은 A가 B/C를 각각 호출하므로 4명이 동시에 작업 가능.

---

## 4. 모듈 분담

| 모듈                    | 파일                                                 | 담당   | 핵심 라이브러리                                        |
| ----------------------- | ---------------------------------------------------- | ------ | ------------------------------------------------------ |
| A — Proxy Core          | `agentguard/module_a/{addon,pipeline,api_parser}.py` | **\_** | `mitmproxy`                                            |
| B — Detection Engine    | `agentguard/detection.py`                            | **\_** | `presidio-analyzer`, `re`                              |
| C — Tokenizer & Storage | `agentguard/tokenizer.py`                            | **\_** | `Faker`, `hashlib`, (`sqlite3`, `cryptography`는 옵션) |
| D — TUI & Demo          | `agentguard/tui.py`                                  | **\_** | `rich`                                                 |

(상세 인터페이스 및 책임 범위는 `IMPLEMENTATION.md` 참고)

### 4-1. ⭐ 모듈 간 인터페이스 합의 (킥오프 5분 안에 결정)

```python
# B 모듈 (detection.py)
def detect(text: str) -> list[dict]:
    """returns [{type: str, value: str, start: int, end: int, confidence: float}, ...]"""

# C 모듈 (tokenizer.py)
def tokenize(value: str, type: str, session_id: str) -> str:
    """진짜 → 가짜. 같은 session에서 같은 진짜 → 항상 같은 가짜."""

def restore(text: str, session_id: str) -> str:
    """응답에서 가짜 → 진짜 모두 복원."""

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

| 종류           | 패턴                                    |
| -------------- | --------------------------------------- |
| AWS Access Key | `AKIA[0-9A-Z]{16}`                      |
| GitHub Token   | `gh[ps]_[A-Za-z0-9]{36,}`               |
| OpenAI Key     | `sk-[A-Za-z0-9]{48}`                    |
| Anthropic Key  | `sk-ant-[A-Za-z0-9_-]{95}`              |
| Private Key    | `-----BEGIN (RSA\|EC) PRIVATE KEY-----` |
| 한국 휴대폰    | `01[016789]-?\d{3,4}-?\d{4}`            |
| 주민등록번호   | `\d{6}-?[1-4]\d{6}` + 체크섬 검증       |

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

| 원본                   | 가짜                                              | 방식                  |
| ---------------------- | ------------------------------------------------- | --------------------- |
| `AKIAIOSFODNN7EXAMPLE` | `AKIAAB12CD34EF56GH78`                            | AWS 키 형식 유지      |
| `김민수`               | `박지훈`                                          | Faker `ko_KR`         |
| `010-1234-5678`        | `010-8273-4019`                                   | 한국 휴대폰 형식 유지 |
| `900101-1234567`       | `850230-1456789` (체크섬 통과 + 존재 불가능 날짜) | **5-3 참고**          |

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

| 옵션                             | 사용 시점                     | 보안 수준               | 구현 난이도 |
| -------------------------------- | ----------------------------- | ----------------------- | ----------- |
| **(A) In-memory dict** (default) | **MVP, 데모, 일반 사용**      | 최고 (디스크에 안 닿음) | 매우 낮음   |
| (B) 암호화 SQLite                | 옵션 (재시작 후 복원 필요 시) | 높음                    | 중간        |
| (C) 평문 SQLite                  | 디버깅 전용                   | 낮음 (사용 자제)        | 낮음        |

**MVP는 옵션 A (in-memory dict)**:

```python
# tokenizer.py 모듈 전역
_mappings: dict[str, dict[str, dict]] = {}  # session_id → {fake: {real, type}}
```

이 방식의 장점:

- **데이터가 디스크에 닿지 않음** — 보안 모델 측면에서 가장 단순하고 강력
- 프로세스 종료 = 매핑 즉시 소멸
- 9시간 해커톤에 적합
- 발표 답변: "매핑은 메모리에만 존재하며 프로세스 종료 시 사라집니다."

**옵션 B (시간 남으면 추가)** — 암호화 SQLite:

암호화 키 발급/관리 우선순위:

1. OS keychain (`keyring` 라이브러리)
2. `.env`의 `AGENTGUARD_SECRET_KEY` (32바이트 hex)
3. 프로세스 시작 시 자동 발급된 in-memory 키

암호화 방식: AES-256-GCM (`cryptography` 라이브러리), `mappings.real`만 암호화.

발표에서의 답변 스크립트:

> "기본은 in-memory입니다. 디스크에 매핑이 닿지 않습니다. 영속성이 필요한 환경에서는 OS keychain 또는 사용자 발급 secret으로 AES-256-GCM 암호화 SQLite 옵션을 사용합니다."

### 5-6. session_id 기반 격리

매핑은 항상 `session_id` 단위로 격리된다. 같은 프로세스에서 여러 세션이 동시에 돌아도 서로의 매핑을 못 본다.

```python
# A → C 호출 시 항상 session_id 전달
tokenizer.tokenize("김민수", "KR_NAME", session_id="s_a3b7")
tokenizer.restore("박지훈님께...", session_id="s_a3b7")
```

`session_id`는 `agentguard run` 시작 시 1회 발급 (UUID 8자리), 환경변수 `AGENTGUARD_SESSION_ID`로 mitmproxy addon에 전달.

### 5-6. ⭐ 응답 처리 — `stream: false` 강제 방식 (채택)

**문제**: Anthropic SSE 스트리밍에서 fake 토큰이 청크 경계에서 쪼개짐. 청크 단위 그대로 통과시키면 매칭 불가.

```
청크1: "...키는 AKIAF"
청크2: "AKE12345ABC"
청크3: "DEFG 입니다..."
```

**검토한 3가지 방식 + 신규 채택안**:

| 방식                             | 설명                                         | 실시간성            | 구현 난이도   | 채택       |
| -------------------------------- | -------------------------------------------- | ------------------- | ------------- | ---------- |
| ~~A. Buffer-and-replay~~         | SSE 전체 수신 후 복원, SSE로 재전송          | ❌ 응답 끝까지 대기 | 중간          | 보류       |
| ~~B. Sliding-window~~            | lookback 버퍼로 안정 부분만 flush            | ✅ 진짜 스트리밍    | 높음          | v2         |
| ~~C. Line/punctuation-buffered~~ | 줄바꿈/문장부호 단위로 flush                 | △ 부분적 스트리밍   | 중간          | 보류       |
| **D. `stream: false` 강제**      | 요청 단계에서 stream 끔 → JSON 응답으로 받음 | ❌ 한 번에 도착     | **매우 낮음** | **✅ MVP** |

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

### 5-7. Response Restoration — 퍼지 매칭

| 시나리오             | 대응                                |
| -------------------- | ----------------------------------- |
| 정상 매칭            | 단순 `replace`                      |
| LLM이 공백/대시 삽입 | 퍼지 매칭 (공백/대시/대소문자 무시) |
| 복원 실패            | TUI에 "⚠ 1개 토큰 복원 실패" 경고   |

---

## 6. 요청 라이프사이클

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
          - 텍스트 추출 → Detection: AWS_ACCESS_KEY 발견
          - Tokenize: AKIAFAKE12345ABCDEFG
          - 매핑 메모리 저장 (또는 옵션으로 SQLite 암호화)
          - 본문 재구성
T+155ms   진짜 서버에 TLS₂로 변조된 본문 전송 (stream: false)
T+2000ms  Anthropic 일반 JSON 응답 도착 (Content-Type: application/json)
T+2001ms  ★ AgentGuard가 응답 손에 쥠 (Module A: pipeline.process_response)
          - JSON 파싱 → content[].text 추출
          - tokenizer.restore() 호출 → 가짜 → 진짜 복원
          - JSON 재조립
T+2002ms  복원된 응답을 claude에게 JSON으로 전송 (TLS₁)
T+2003ms  claude가 화면에 출력
```

**stream=false 강제로 단순화된 점**:

- SSE 이벤트 파싱 없음
- 청크 경계 처리 없음
- 응답이 mitmproxy의 표준 `flow.response.content` 한 번에 도착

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

| 모드                   | 명령                                       | 특징                   |
| ---------------------- | ------------------------------------------ | ---------------------- |
| 명시적 래핑            | `agentguard run -- claude`                 | 의도한 명령에만 적용   |
| 셸 alias               | `alias claude='agentguard run -- claude'`  | 자동 적용              |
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

### 8-3. Scenario C — 멀티턴 일관성

- **1차**: 위 Scenario B
- **2차**: "김민수 고객님께 한 번 더 리마인더 보내줘."

**확인 포인트**: TUI에 `[REUSE]` 표시. 김민수 → 항상 박지훈으로 동일 매핑.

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

| 한계                                                  | 대응 / 포지셔닝                                      |
| ----------------------------------------------------- | ---------------------------------------------------- |
| 완벽한 탐지 불가능                                    | "Defense in depth의 한 층"으로 포지셔닝              |
| LLM이 토큰 변형 가능                                  | 95~98% 복원률, 퍼지 매칭 + 실패 경고                 |
| 의미적 민감 데이터 미탐지                             | v2 ML 기반 탐지 로드맵                               |
| CA 설치 마찰 (1회)                                    | `agentguard init` 자동화                             |
| **MVP는 `stream: false` 강제 (실시간 타이핑 효과 X)** | **v2: sliding-window 기반 진짜 스트리밍**            |
| 매핑이 메모리에만 존재 (재시작 시 손실)               | v2: 옵션 SQLite + AES-256-GCM 암호화                 |
| TLS pinning 도구 불가                                 | claude/codex/gemini는 pinning 안 함 (사전 검증 완료) |
| gRPC 미지원                                           | REST API만                                           |

---

## 10. 차별화

| 항목              | LLM Guard   | Presidio   | Custom SDK Wrap | **AgentGuard**                               |
| ----------------- | ----------- | ---------- | --------------- | -------------------------------------------- |
| 가로챔 위치       | 서버 사이드 | 라이브러리 | 에이전트별      | **로컬 프록시 (중립)**                       |
| Format-preserving | ✗           | ✗          | 일부            | **✓**                                        |
| 멀티턴 일관성     | ✗           | ✗          | ✗               | **✓ (결정적 해싱)**                          |
| 한국어 PII        | ✗           | 약함       | ✗               | **✓ (체크섬 포함)**                          |
| 매핑 보안         | N/A         | N/A        | N/A             | **✓ (in-memory default + 옵션 AES-256-GCM)** |
| 에이전트 무관     | ✗           | N/A        | ✗               | **✓**                                        |

**핵심 셀링 포인트 5가지**:

1. **Format-preserving tokenization** — LLM이 안 헷갈림
2. **한국어 PII 전용** — 주민번호 체크섬, 사업자번호, 카카오/네이버
3. **에이전트 중립** — claude, codex, gemini, opencode 다 됨
4. **매핑이 디스크에 안 닿음** — in-memory default, 옵션 keychain + AES-256-GCM
5. **cmux 한 줄 통합** — zero-config

---

## 11. 9시간 시간표

| 시간          | Phase                        | 목표                                                                                 | 산출물                    |
| ------------- | ---------------------------- | ------------------------------------------------------------------------------------ | ------------------------- |
| 09:00 ~ 09:15 | **Phase 0: 킥오프**          | 역할 재확인, **Node.js 프록시 / TLS pinning / `stream:false` 검증**, 인터페이스 합의 | 검증 체크리스트           |
| 09:15 ~ 11:00 | **Phase 1: 독립 개발**       | 각 모듈 뼈대. **A는 Mock B/C로 독립 개발**                                           | 4개 모듈 import 가능      |
| 11:00 ~ 11:30 | **체크포인트 #1**            | 컴포넌트 데모, **A 모듈 에코 프록시 + Mock B/C로 1회 왕복 성공**                     | 통과 여부 결정            |
| 11:30 ~ 13:00 | **Phase 2: 통합 시작**       | A의 Mock 제거, 진짜 B/C 연결                                                         | 첫 detect → tokenize 흐름 |
| 13:00 ~ 13:30 | 점심 + 스탠드업              |                                                                                      |                           |
| 13:30 ~ 15:30 | **Phase 3: 통합 + 멀티턴**   | 첫 E2E 동작, 응답 복원, session_id 격리                                              | claude code 1회 정상 왕복 |
| 15:30         | **체크포인트 #2: 기능 동결** | 신규 기능 금지                                                                       |                           |
| 15:30 ~ 17:00 | **Phase 4: 데모 완성**       | 시나리오 3개 E2E 테스트, **좌우 분할 영상 녹화**                                     | 백업 영상                 |
| 17:00 ~ 17:45 | **Phase 5: 최종 리허설**     | 피칭 2회 + 백업 영상 확인                                                            |                           |
| 17:45 ~ 18:00 | 제출                         |                                                                                      |                           |

### 11-1. Phase 0 검증 체크리스트 (09:00 ~ 09:15)

| 항목                          | 통과 조건                                                                      | 실패 시 fallback                                  |
| ----------------------------- | ------------------------------------------------------------------------------ | ------------------------------------------------- |
| Node.js HTTPS_PROXY 인식      | `HTTPS_PROXY=... claude code` 시 mitmproxy 로그에 요청 잡힘                    | `NODE_OPTIONS="--require global-agent/bootstrap"` |
| TLS pinning 부재              | mitmproxy CA로 핸드셰이크 정상                                                 | 도구 버전 다운그레이드                            |
| **`stream: false` 응답 처리** | claude code가 `stream:true` 보낸 후 서버가 `stream:false`로 응답해도 정상 출력 | buffer-and-replay 방식으로 전환                   |

### 11-2. Phase 1 마지노선 (절대 사수)

> **11:00 체크포인트까지: claude code → 프록시 → Anthropic 한 번이라도 왕복 성공.**

이게 안 되면 데모 자체가 무너진다. Phase 1 전반에 A 담당자는 detection/tokenization은 무시하고 **에코 프록시**(요청을 그대로 통과시키며 본문을 로깅)부터 만들 것. **Mock B/C 모듈로 독립 개발 가능**.

---

## 12. 발표 준비

### 12-1. 발표자

- **메인 발표자**: Module D 담당 (TUI 시연이 곧 발표 무기)
- **백업 발표자**: Module A 담당 (기술 질의응답 강함)

### 12-2. 발표 흐름 (5분 가정)

| 시간        | 내용                                                  |
| ----------- | ----------------------------------------------------- |
| 0:00 ~ 0:30 | 문제 (CVE 두 건 + 삼성 사례)                          |
| 0:30 ~ 1:00 | 솔루션 한 그림                                        |
| 1:00 ~ 3:00 | **라이브 데모 — 좌우 분할 화면** (시나리오 A → B → C) |
| 3:00 ~ 4:00 | 차별화 (5가지 셀링 포인트)                            |
| 4:00 ~ 4:30 | 한계 + v2 로드맵                                      |
| 4:30 ~ 5:00 | 마무리 + Q&A 유도                                     |

### 12-3. 예상 Q&A 답변 스크립트

| 질문                                                | 답변                                                                                                                                                                                       |
| --------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| "매핑은 어디 저장되나요?"                           | "기본은 in-memory 메모리입니다. 디스크에 닿지 않습니다. 영속성이 필요하면 옵션으로 OS keychain + AES-256-GCM 암호화 SQLite를 제공합니다." (5-5 참고)                                       |
| "한국 개인정보보호법 위반이라고 했는데 정확한가요?" | "위반이라고 단정하지는 않았습니다. 동의·고지 절차가 현실적으로 어려운 워크플로우에서 default-safe를 제공한다는 의미입니다." (1-4 참고)                                                     |
| "탐지 못하는 게 있을 텐데?"                         | "맞습니다. defense in depth의 한 층입니다. v2에서 ML 기반 탐지를 추가합니다."                                                                                                              |
| "스트리밍은 진짜로 되나요?"                         | "MVP는 `stream: false` 강제 방식입니다. 응답이 한 번에 도착합니다. 코드 응답은 사용자가 끝까지 받아 적용하므로 UX 손실이 적습니다. v2에서 sliding-window 기반 진짜 스트리밍을 지원합니다." |
| "TLS pinning이 박힌 도구는요?"                      | "현재 데모 도구들(claude/codex/gemini)은 pinning을 안 한다는 것을 사전 검증했습니다. 향후 pinning 도구 대응은 OS-level 인증서 신뢰 체계로 우회 가능합니다."                                |

---

## 13. 결정 로그

| 결정               | 선택                                                  | 이유                                        |
| ------------------ | ----------------------------------------------------- | ------------------------------------------- |
| 언어               | Python 3.12                                           | mitmproxy/Presidio 친화                     |
| 패키지 매니저      | `uv`                                                  | 속도                                        |
| 가로챔 방식        | HTTPS MITM                                            | 에이전트 무관                               |
| 탐지 엔진          | 정규식 + Presidio + 한국어 커스텀                     | 깊이                                        |
| 토큰 형식          | Format-preserving + 결정적 해싱                       | LLM 호환성 + 일관성                         |
| RRN 방식           | 합성 가짜 (체크섬 통과 + 실존 불가 날짜)              | LLM 친화적 + 충돌 회피                      |
| **응답 처리**      | **`stream: false` 강제 (방식 D)**                     | **구현 단순성, SSE 파싱 회피**              |
| **저장소**         | **In-memory dict (default), 옵션 SQLite**             | **디스크 미접촉으로 보안 강화, MVP 단순화** |
| **B/C 인터페이스** | **dict 반환, 문자열 타입 식별자**                     | **dataclass 동기화 비용 회피, 9시간 친화**  |
| **A 모듈 구조**    | **3-파일 분리 (`addon` / `pipeline` / `api_parser`)** | **가독성, A 담당자 제안 존중**              |
| **Mock B/C**       | **Phase 1에 사용**                                    | **A의 독립 개발 + 병렬화 핵심**             |
| TUI                | Rich                                                  | 학습 곡선 낮음                              |
| 타겟 LLM           | Anthropic 우선, Gemini 차순                           | claude code가 메인 데모                     |
| OS                 | macOS (cmux 환경)                                     | 데모 통일                                   |
| 발표자             | Module D 담당 / 백업 Module A                         | 정해두지 않으면 흔들림                      |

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
│   ├── test_tui.py
│   └── fixtures/
└── agentguard/
    ├── __init__.py
    ├── types.py            # 문자열 상수 (공통)
    ├── events.py           # 이벤트 버스 (공통)
    ├── module_a/           # ★ Module A 분리
    │   ├── __init__.py
    │   ├── addon.py        # mitmproxy 진입점 (~30줄)
    │   ├── pipeline.py     # 요청/응답 흐름 (~80줄)
    │   └── api_parser.py   # Anthropic JSON 처리 (~100줄)
    ├── detection.py        # Module B
    ├── tokenizer.py        # Module C
    ├── tui.py              # Module D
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
touch agentguard/__init__.py agentguard/{types,events,detection,tokenizer,tui}.py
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
