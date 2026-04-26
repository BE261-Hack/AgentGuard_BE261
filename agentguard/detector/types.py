from __future__ import annotations

"""
공통 타입 식별자. 모든 모듈이 이 파일만 import한다.

탐지된 민감정보의 dict 형식 (계약):
    {
        "type": str,         # 아래 상수 중 하나
        "value": str,        # 원본 문자열
        "start": int,        # 입력 텍스트 내 시작 인덱스 (0-based)
        "end": int,          # exclusive
        "confidence": float, # 0.0 ~ 1.0
    }
"""

# ── 시크릿 / API 키 ──────────────────────────────────
AWS_ACCESS_KEY  = "AWS_ACCESS_KEY"
AWS_SECRET_KEY  = "AWS_SECRET_KEY"
GITHUB_TOKEN    = "GITHUB_TOKEN"
OPENAI_KEY      = "OPENAI_KEY"
ANTHROPIC_KEY   = "ANTHROPIC_KEY"
GOOGLE_API_KEY  = "GOOGLE_API_KEY"
PRIVATE_KEY     = "PRIVATE_KEY"
GENERIC_API_KEY = "GENERIC_API_KEY"

# ── 한국 PII ─────────────────────────────────────────
KR_NAME      = "KR_NAME"
KR_PHONE     = "KR_PHONE"
KR_RRN       = "KR_RRN"        # 주민등록번호
KR_BRN       = "KR_BRN"        # 사업자등록번호
KR_KAKAO_KEY = "KR_KAKAO_KEY"
KR_NAVER_KEY = "KR_NAVER_KEY"

# ── 일반 PII (Presidio) ──────────────────────────────
EMAIL       = "EMAIL"
IP_ADDRESS  = "IP_ADDRESS"
CREDIT_CARD = "CREDIT_CARD"
URL         = "URL"

# ── 모든 타입 (검증/순회용) ──────────────────────────
ALL_TYPES: tuple[str, ...] = (
    AWS_ACCESS_KEY, AWS_SECRET_KEY, GITHUB_TOKEN,
    OPENAI_KEY, ANTHROPIC_KEY, GOOGLE_API_KEY,
    PRIVATE_KEY, GENERIC_API_KEY,
    KR_NAME, KR_PHONE, KR_RRN, KR_BRN,
    KR_KAKAO_KEY, KR_NAVER_KEY,
    EMAIL, IP_ADDRESS, CREDIT_CARD, URL,
)

# ── LLM Provider 식별자 (Module A 내부용) ────────────
PROVIDER_ANTHROPIC = "anthropic"
PROVIDER_GEMINI    = "gemini"
PROVIDER_OPENAI    = "openai"
