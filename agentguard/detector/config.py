from __future__ import annotations

"""
detector 모듈 환경변수 설정 로더.

프로세스 시작 시 1회만 읽어서 모듈 레벨 상수로 노출한다.
python-dotenv가 없어도 os.environ 만으로 동작한다.
"""

import os
from pathlib import Path

# detector 폴더 안의 .env 파일 로드 (없으면 무시)
_ENV_PATH = Path(__file__).parent / ".env"


def _load_env_file(path: Path) -> None:
    """python-dotenv 없이도 동작하는 최소 .env 파서.
    이미 os.environ에 설정된 값은 덮어쓰지 않는다 (실제 환경변수 우선).
    """
    if not path.exists():
        return
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


try:
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=_ENV_PATH, override=False)
except ImportError:
    _load_env_file(_ENV_PATH)


def _bool(key: str, default: bool) -> bool:
    v = os.environ.get(key, "").strip().lower()
    if v in ("1", "true", "yes"):
        return True
    if v in ("0", "false", "no"):
        return False
    return default


def _float(key: str, default: float) -> float:
    try:
        return float(os.environ.get(key, default))
    except (TypeError, ValueError):
        return default


# ── 탐지 엔진 토글 ────────────────────────────────────────────────────────────

# Presidio(이메일·IP·신용카드·URL) 사용 여부. 초기 로딩 ~2초 소요.
PRESIDIO_ENABLED: bool = _bool("AGENTGUARD_PRESIDIO_ENABLED", default=True)

# 한국어 이름 탐지 사용 여부. 오탐 민감도 조정이 필요할 때 끔.
KR_NAME_ENABLED: bool = _bool("AGENTGUARD_KR_NAME_ENABLED", default=True)

# ── 탐지 임계값 ──────────────────────────────────────────────────────────────

# 이 confidence 미만의 결과는 최종 반환에서 제외 (0.0 ~ 1.0)
DETECTION_THRESHOLD: float = _float("AGENTGUARD_DETECTION_THRESHOLD", default=0.65)

# 한국 이름 최소 confidence (DETECTION_THRESHOLD 와 별도로 조정 가능)
KR_NAME_THRESHOLD: float = _float("AGENTGUARD_KR_NAME_THRESHOLD", default=0.65)

# ── AWS Secret Key 엔트로피 컷오프 ───────────────────────────────────────────

# Shannon 엔트로피가 이 값 미만이면 AWS Secret Key false positive로 간주
AWS_SECRET_ENTROPY_MIN: float = _float("AGENTGUARD_AWS_SECRET_ENTROPY_MIN", default=4.0)

# 범용 env 시크릿(GENERIC_API_KEY) 엔트로피 컷오프
GENERIC_SECRET_ENTROPY_MIN: float = _float("AGENTGUARD_GENERIC_SECRET_ENTROPY_MIN", default=3.5)

# ── 디버그 ────────────────────────────────────────────────────────────────────

# True 이면 탐지 결과를 stderr에 출력
DEBUG: bool = _bool("AGENTGUARD_DEBUG", default=False)

# ── 세션 ─────────────────────────────────────────────────────────────────────

# Module A(proxy)가 발급한 세션 ID. 탐지 단독 실행 시에는 기본값 사용.
SESSION_ID: str = os.environ.get("AGENTGUARD_SESSION_ID", "default")
