from __future__ import annotations

"""
Module B — Detection Engine

공개 인터페이스:
    detect(text: str) -> list[dict]
        단일 텍스트에서 모든 시크릿/PII를 탐지한다.
        결과 dict: {type, value, start, end, confidence}

    detect_batch(texts: list[str]) -> dict
        여러 입력문을 해시테이블에 저장한 뒤 각각 탐지하고,
        text_hash -> {text_preview, detections, count} 형태의
        JSON-serializable dict를 반환한다. (Module A로 전달용)

탐지 스택:
    1. 정규식  — API 키, 토큰, 한국 PII
    2. .env 파일 KEY=VALUE 패턴 — 컨텍스트 기반 시크릿
    3. Presidio — 이메일, IP, 신용카드, URL (lazy init)
    4. 한국어 커스텀 — 이름 (성씨 + 호칭 가산점)
"""

import hashlib
import json
import math
import re
from collections import Counter
from collections.abc import Callable
from typing import Any

from agentguard.detector import types as T
from agentguard.detector import config as cfg
from agentguard.detector.events import emit

# ─── 해시테이블 캐시 ──────────────────────────────────────────────────────────
# key: SHA-256[:16] of text  →  value: 탐지 결과 리스트
_detection_cache: dict[str, list[dict]] = {}


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# ─── 공개 API ─────────────────────────────────────────────────────────────────

def detect(text: str) -> list[dict]:
    """텍스트에서 모든 시크릿/PII를 탐지.

    반환 dict 형식:
        {"type": str, "value": str, "start": int, "end": int, "confidence": float}

    type은 agentguard.types의 상수 중 하나.
    결과는 start 오름차순 정렬됨.
    중복/오버랩 시 confidence 높은 것, 같으면 더 긴 매치 우선.
    """
    h = _text_hash(text)
    if h in _detection_cache:
        return _detection_cache[h]

    raw: list[dict] = []
    raw += _detect_regex(text)
    raw += _detect_env_file(text)
    if cfg.PRESIDIO_ENABLED:
        raw += _detect_presidio(text)
    if cfg.KR_NAME_ENABLED:
        raw += _detect_korean(text)

    filtered = [d for d in raw if d["confidence"] >= cfg.DETECTION_THRESHOLD]
    resolved = _resolve_overlaps(
        sorted(filtered, key=lambda d: (d["start"], -d["confidence"]))
    )
    _detection_cache[h] = resolved

    if cfg.DEBUG:
        import sys
        for d in resolved:
            print(f"[detector] {d['type']} '{d['value'][:30]}' conf={d['confidence']}", file=sys.stderr)

    if resolved:
        type_summary = ",".join(sorted({d["type"] for d in resolved}))
        emit("detection",
             request_id=None,
             type=type_summary,
             count=len(resolved))

    return resolved


def detect_batch(texts: list[str]) -> dict:
    """입력문 리스트를 해시테이블에 저장 후 탐지.

    동일 텍스트는 한 번만 탐지하고 캐시를 재사용한다.
    Module A에 JSON으로 전달할 수 있는 dict를 반환한다.

    반환 형식:
        {
            "session_id": str,
            "results": {
                "<text_hash>": {
                    "text_preview": str,
                    "detections": list[dict],
                    "count": int,
                    "types_found": list[str],
                },
                ...
            }
        }
    """
    # 해시테이블: hash -> 원본 텍스트 (중복 역참조용)
    hash_table: dict[str, str] = {}
    results: dict[str, dict] = {}

    for text in texts:
        h = _text_hash(text)
        if h not in hash_table:
            hash_table[h] = text

        detections = detect(text)
        results[h] = {
            "text_preview": text[:80] + "…" if len(text) > 80 else text,
            "detections": detections,
            "count": len(detections),
            "types_found": sorted({d["type"] for d in detections}),
        }

    return {
        "session_id": cfg.SESSION_ID,
        "results": results,
    }


def to_json_response(text: str, detections: list[dict]) -> dict:
    """단일 텍스트의 탐지 결과를 Module A 전달용 JSON dict로 변환."""
    return {
        "session_id": cfg.SESSION_ID,
        "text_hash": _text_hash(text),
        "detections": detections,
        "count": len(detections),
        "types_found": sorted({d["type"] for d in detections}),
    }


# ─── 정규식 패턴 ──────────────────────────────────────────────────────────────

# (type_str, compiled_regex, base_confidence, optional_validator)
_PATTERNS: list[tuple[str, re.Pattern, float, Callable[[str], bool] | None]] = [
    # ── AWS ──
    (T.AWS_ACCESS_KEY,
     re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
     0.99, None),
    (T.AWS_SECRET_KEY,
     re.compile(r"(?<![A-Za-z0-9/+=])[A-Za-z0-9/+=]{40}(?![A-Za-z0-9/+=])"),
     0.85, lambda s: _shannon_entropy(s) > cfg.AWS_SECRET_ENTROPY_MIN),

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

    # ── 카카오 ──
    (T.KR_KAKAO_KEY,
     re.compile(r"\bKakaoAK\s+[A-Za-z0-9]{32,}\b"),
     0.90, None),

    # ── 한국 PII (정규식) ──
    # 한국어는 Python re에서 \w 로 인식되어 \b가 한글 앞뒤에서 동작 안 함.
    # (?<!\d) / (?!\d) 로 숫자 연속만 차단.
    (T.KR_PHONE,
     re.compile(r"(?<!\d)01[016789][- ]?\d{3,4}[- ]?\d{4}(?!\d)"),
     0.95, None),
    (T.KR_RRN,
     re.compile(r"(?<!\d)\d{6}[- ]?[1-4]\d{6}(?!\d)"),
     0.60, None),   # 체크섬 통과 시 0.99로 부스트
    (T.KR_BRN,
     re.compile(r"(?<!\d)\d{3}[- ]?\d{2}[- ]?\d{5}(?!\d)"),
     0.60, None),   # 체크섬 통과 시 0.95로 부스트

    # ── 일반 ──
    (T.EMAIL,
     re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
     0.90, None),
]


def _detect_regex(text: str) -> list[dict]:
    out: list[dict] = []
    for type_, pat, base_conf, validator in _PATTERNS:
        for m in pat.finditer(text):
            value = m.group(0)
            if validator is not None and not validator(value):
                continue

            conf = base_conf
            if type_ == T.KR_RRN:
                if not _validate_rrn(value):
                    continue
                conf = 0.99
            elif type_ == T.KR_BRN:
                if not _validate_brn(value):
                    continue
                conf = 0.95

            out.append({
                "type": type_,
                "value": value,
                "start": m.start(),
                "end": m.end(),
                "confidence": conf,
            })
    return out


# ─── .env / KEY=VALUE 파일 패턴 ───────────────────────────────────────────────

# (type_str, compiled_regex_with_capture_group, base_confidence)
# 그룹 1이 실제 시크릿 값
_ENV_PATTERNS: list[tuple[str, re.Pattern, float]] = [
    # AWS
    (T.AWS_ACCESS_KEY,
     re.compile(r"(?i)AWS_ACCESS_KEY(?:_ID)?\s*[=:]\s*(AKIA[0-9A-Z]{16})"),
     0.99),
    (T.AWS_SECRET_KEY,
     re.compile(r"(?i)AWS_SECRET(?:_ACCESS)?_KEY\s*[=:]\s*([A-Za-z0-9/+=]{40})"),
     0.95),

    # GitHub
    (T.GITHUB_TOKEN,
     re.compile(r"(?i)GITHUB_TOKEN\s*[=:]\s*(gh[psour]_[A-Za-z0-9]{36,255})"),
     0.99),

    # OpenAI
    (T.OPENAI_KEY,
     re.compile(r"(?i)OPENAI_API_KEY\s*[=:]\s*(sk-[A-Za-z0-9]{48})"),
     0.99),

    # Anthropic
    (T.ANTHROPIC_KEY,
     re.compile(r"(?i)ANTHROPIC_API_KEY\s*[=:]\s*(sk-ant-[A-Za-z0-9_-]{95,})"),
     0.99),

    # Google
    (T.GOOGLE_API_KEY,
     re.compile(r"(?i)GOOGLE(?:_MAPS|_CLOUD|_API)?_KEY\s*[=:]\s*(AIza[0-9A-Za-z_-]{35})"),
     0.99),

    # 네이버
    (T.KR_NAVER_KEY,
     re.compile(r"(?i)NAVER_(?:CLIENT_(?:ID|SECRET)|API_KEY)\s*[=:]\s*([A-Za-z0-9_-]{16,})"),
     0.95),

    # 카카오
    (T.KR_KAKAO_KEY,
     re.compile(r"(?i)KAKAO(?:_REST)?(?:_API)?_KEY\s*[=:]\s*([A-Za-z0-9_-]{16,})"),
     0.95),

    # 범용 고엔트로피 시크릿 (SECRET, TOKEN, PASSWORD, PRIVATE_KEY 이름 가진 env 변수)
    # (?m)^[ \t]* → 줄 시작에서만 매칭 (대화 중간 "TOKEN: xxx" 오탐 방지)
    (T.GENERIC_API_KEY,
     re.compile(
         r"(?im)^[ \t]*(?:SECRET|TOKEN|PASSWORD|PASSWD|PWD|PRIVATE_KEY|API_KEY)"
         r"(?:_[A-Z0-9_]*)?\s*[=:]\s*([^\s\n\"'`]{16,})"
     ),
     0.80),
]


def _detect_env_file(text: str) -> list[dict]:
    """KEY=VALUE 형식에서 시크릿을 탐지.

    캡처 그룹 위치를 기반으로 value의 start/end를 정확히 추출한다.
    GENERIC_API_KEY는 엔트로피 필터를 추가로 적용한다.
    """
    out: list[dict] = []
    for type_, pat, base_conf in _ENV_PATTERNS:
        for m in pat.finditer(text):
            value = m.group(1)

            # 범용 패턴은 엔트로피 필터로 false positive 줄이기
            if type_ == T.GENERIC_API_KEY and _shannon_entropy(value) < cfg.GENERIC_SECRET_ENTROPY_MIN:
                continue

            # 중복 탐지 방지: _PATTERNS에서 이미 잡히는 타입은 건너뜀
            # (오버랩 해결에서 처리되지만 조기 차단이 더 효율적)
            if type_ in (T.EMAIL, T.KR_PHONE, T.KR_RRN, T.KR_BRN):
                continue

            out.append({
                "type": type_,
                "value": value,
                "start": m.start(1),
                "end": m.end(1),
                "confidence": base_conf,
            })
    return out


# ─── Presidio 통합 ────────────────────────────────────────────────────────────

_presidio_engine: Any = None


def _get_presidio_engine() -> Any:
    """Lazy 초기화. 첫 호출에 ~2초 소요."""
    global _presidio_engine
    if _presidio_engine is None:
        from presidio_analyzer import AnalyzerEngine
        _presidio_engine = AnalyzerEngine()
    return _presidio_engine


# Presidio 엔티티 → 우리 타입 상수
# 한국 PII는 커스텀이 더 정확하므로 PERSON, PHONE_NUMBER 제외
_PRESIDIO_MAP: dict[str, str] = {
    "EMAIL_ADDRESS": T.EMAIL,
    "IP_ADDRESS":    T.IP_ADDRESS,
    "CREDIT_CARD":   T.CREDIT_CARD,
    "URL":           T.URL,
}


def _detect_presidio(text: str) -> list[dict]:
    try:
        engine = _get_presidio_engine()
    except Exception:
        return []  # Presidio 로딩 실패해도 다른 엔진은 동작해야 함

    try:
        results = engine.analyze(
            text=text,
            language="en",
            entities=list(_PRESIDIO_MAP.keys()),
        )
    except Exception:
        return []

    out: list[dict] = []
    for r in results:
        mapped_type = _PRESIDIO_MAP.get(r.entity_type)
        if mapped_type is None:
            continue
        out.append({
            "type": mapped_type,
            "value": text[r.start:r.end],
            "start": r.start,
            "end": r.end,
            "confidence": r.score,
        })
    return out


# ─── 한국어 이름 탐지 ─────────────────────────────────────────────────────────

# 통계청 기준 빈도 높은 성씨 (복합 성씨 우선 매칭 위해 길이 내림차순 정렬)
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

# 일반 단어 중 성씨로 시작하는 것들 (오탐 방지)
NAME_BLACKLIST: set[str] = {
    "이것", "이거", "이번", "이전", "이후", "이상", "이하", "이런", "이래",
    "이름", "이메일", "이용",
    "박스", "박수", "박해", "박살", "박자",
    "정말", "정확", "정도", "정부", "정책", "정치", "정신", "정보", "정상",
    "강력", "강조", "강원", "강의",
    "한국", "한번", "한참", "한쪽", "한편", "한해",
    "안녕", "안전", "안내", "안쪽", "안주",
    "오늘", "오전", "오후", "오류", "오해",
    "신기", "신문", "신고", "신청", "신호", "신원",
    "조금", "조건", "조사", "조정",
    "송금", "송신", "송출",
    "전체", "전부", "전국", "전혀", "전기", "전문", "전화",
    "고객", "고민", "고기", "고개", "고장",
    "문제", "문화", "문서", "문의", "문자",
    "진짜", "진행", "진단", "진료",
    "주문", "주말", "주식", "주의", "주변", "주제", "주소", "주민",
    "구매", "구체", "구분", "구역",
    "민감", "민간", "민원",
    "유저", "유명", "유일", "유효", "유지",
    "양쪽", "양해", "양식",
    "현재", "현실", "현금", "현장",
    "최근", "최고", "최대", "최소", "최선",
    "도움", "도시", "도서", "도구", "도착",
    "성명", "성함", "성별", "성장", "성씨",
    "공지", "공개", "공유", "공식",
    "서명", "서식", "서류",
}

# 호칭/문맥 가산점
_TITLES_AFTER: tuple[str, ...] = (
    "님", "씨", "기자", "선생", "선생님", "대표", "대표님",
    "부장", "부장님", "과장", "과장님", "팀장", "팀장님",
    "교수", "교수님", "박사", "박사님", "사장", "사장님", "회장",
    "사원", "주임", "대리", "차장", "이사", "상무", "전무",
)
_TITLES_BEFORE: tuple[str, ...] = (
    # 관계어 (자연어 문맥)
    "고객", "환자", "의뢰인", "회원",
    # 라벨형 (표·폼·키-값 포맷에서 "라벨: 값" 으로 등장)
    "이름", "성명", "성함", "고객명", "회원명", "사용자명",
    "담당자", "담당", "직원", "사원", "사용자", "유저",
    "발신자", "수신자", "보낸이", "받는이",
    "작성자", "신청자", "예약자", "구매자", "보호자",
    "대표자", "책임자", "관리자",
)

# 라벨 + 구분자 패턴 — 표/폼/키-값 형식을 잡기 위함.
# 예: "이름: 김민수", "성명\t김민수", "담당자 = 김민수", "고객명：홍길동"
_LABEL_BEFORE_RE = re.compile(
    r"(?:^|[^가-힣A-Za-z0-9])(?:"
    + "|".join(re.escape(t) for t in _TITLES_BEFORE)
    + r")\s*[:：=\t]\s*$"
)


def _build_name_regex() -> re.Pattern:
    # 복합 성씨 우선 매칭 (길이 내림차순)
    surnames = "|".join(sorted(KOREAN_SURNAMES, key=lambda x: -len(x)))
    return re.compile(
        r"(?<![가-힣])(?:" + surnames + r")[가-힣]{1,2}(?![가-힣])"
    )


_NAME_RE = _build_name_regex()


def _detect_korean(text: str) -> list[dict]:
    out: list[dict] = []
    for m in _NAME_RE.finditer(text):
        candidate = m.group(0)

        if len(candidate) < 2:
            continue
        if candidate in NAME_BLACKLIST or candidate[:2] in NAME_BLACKLIST:
            continue

        conf = 0.65

        # 가산점: 뒤 호칭 (공백 한 칸 허용, 예: "김민수 님", "김민수 고객님")
        tail = text[m.end():m.end() + 8]
        for t in _TITLES_AFTER:
            if t in tail:
                conf += 0.25
                break

        # 가산점: 앞 문맥 (자연어 관계어 + 라벨형 표·폼)
        head = text[max(0, m.start() - 12):m.start()]
        before_hit = False
        for t in _TITLES_BEFORE:
            if head.endswith(t) or head.endswith(t + " "):
                conf += 0.20
                before_hit = True
                break
        # 라벨 + 구분자 패턴 ("이름: ", "성명\t", "담당자 = " 등)
        if not before_hit and _LABEL_BEFORE_RE.search(head):
            conf += 0.20

        # 가산점: 인사말 근처
        wider_head = text[max(0, m.start() - 15):m.start()]
        if any(g in wider_head for g in ("안녕하세요", "안녕히", "반갑습니다")):
            conf += 0.10

        conf = min(conf, 0.95)

        # 임계값 미만 제외 (오탐 보수적 처리)
        if conf < cfg.KR_NAME_THRESHOLD:
            continue

        out.append({
            "type": T.KR_NAME,
            "value": candidate,
            "start": m.start(),
            "end": m.end(),
            "confidence": conf,
        })
    return out


# ─── 오버랩 해결 ──────────────────────────────────────────────────────────────

def _resolve_overlaps(detections: list[dict]) -> list[dict]:
    """오버랩 발생 시 (confidence, length) 높은 것 우선."""
    if not detections:
        return []
    result = [detections[0]]
    for d in detections[1:]:
        prev = result[-1]
        if d["start"] < prev["end"]:  # overlap
            d_score = (d["confidence"], d["end"] - d["start"])
            prev_score = (prev["confidence"], prev["end"] - prev["start"])
            if d_score > prev_score:
                result[-1] = d
        else:
            result.append(d)
    return result


# ─── 체크섬 검증 ──────────────────────────────────────────────────────────────

def _validate_rrn(rrn: str) -> bool:
    """주민등록번호 체크섬 검증. 입력에 - 또는 공백 포함 가능."""
    digits = [int(c) for c in rrn if c.isdigit()]
    if len(digits) != 13:
        return False
    weights = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5]
    s = sum(d * w for d, w in zip(digits[:12], weights))
    expected = (11 - (s % 11)) % 10
    return digits[12] == expected


def _validate_brn(brn: str) -> bool:
    """사업자등록번호 체크섬 검증. 입력에 - 포함 가능."""
    digits = [int(c) for c in brn if c.isdigit()]
    if len(digits) != 10:
        return False
    weights = [1, 3, 7, 1, 3, 7, 1, 3, 5]
    s = sum(d * w for d, w in zip(digits[:9], weights))
    s += (digits[8] * 5) // 10
    expected = (10 - (s % 10)) % 10
    return digits[9] == expected


def _shannon_entropy(s: str) -> float:
    """Shannon 엔트로피 (bits/char). 낮으면 단조로운 문자열 → false positive 차단."""
    if not s:
        return 0.0
    counts = Counter(s)
    n = len(s)
    return -sum((c / n) * math.log2(c / n) for c in counts.values())
