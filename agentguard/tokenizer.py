"""
Module C — Format-preserving Tokenizer + SQLite 매핑 저장소.

공개 인터페이스:
  tokenize(value, type_, session_id) → str   # 진짜 → 가짜, 매핑 저장
  restore(text, session_id) → str             # 텍스트 내 가짜 → 진짜 복원
  clear_session(session_id) → None            # 세션 매핑 삭제
  get_session_mappings(session_id) → list     # 세션 매핑 조회 (TUI용)

설계:
  - SQLite 영속 저장 (session_id 단위 격리)
  - 인-메모리 인덱스를 캐시로 사용 (빠른 조회)
  - 결정적 시드: 같은 (value, type_, session_id) → 항상 같은 가짜
"""
from __future__ import annotations

import hashlib
import random
import re
import sqlite3
import time
from collections.abc import Callable

from faker import Faker

from agentguard import types as T

# ── DB 설정 ─────────────────────────────────────────────────────────
# 기본값: ":memory:" → RAM에서만 동작, 프로그램 종료 시 자동 휘발.
# 디버그: AGENTGUARD_DEBUG_DB=1 설정 시 ~/agentguard_debug.db 파일로 저장.
#   → DB Browser for SQLite / sqlite3 CLI 등으로 실시간 조회 가능.
import os as _os

_DEBUG = _os.environ.get("AGENTGUARD_DEBUG_DB", "0") == "1"
_DB_PATH = (
    str(_os.path.expanduser("~/agentguard_debug.db")) if _DEBUG else ":memory:"
)


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(_DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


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


_conn = _get_conn()
_init_db(_conn)

# ── 인-메모리 캐시 ──────────────────────────────────────────────────
# (session_id, real, type_) → fake
_real_index: dict[tuple[str, str, str], str] = {}
# (session_id, fake) → real
_fake_index: dict[tuple[str, str], str] = {}


# ── 공개 API ────────────────────────────────────────────────────────

def tokenize(value: str, type_: str, session_id: str) -> str:
    """진짜 → 가짜. 결정적, 멀티턴 일관성 보장. 매핑을 DB에 저장."""
    real_key = (session_id, value, type_)

    # 1. 캐시 히트
    if real_key in _real_index:
        return _real_index[real_key]

    # 2. DB 조회
    row = _conn.execute(
        "SELECT fake FROM mappings WHERE session_id=? AND real=? AND type=?",
        (session_id, value, type_),
    ).fetchone()
    if row:
        fake = row["fake"]
        _real_index[real_key] = fake
        _fake_index[(session_id, fake)] = value
        return fake

    # 3. 신규 생성
    fake = _generate_fake(value, type_, session_id)

    # 4. DB + 캐시 저장
    _conn.execute(
        "INSERT OR IGNORE INTO mappings (session_id, fake, real, type, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (session_id, fake, value, type_, int(time.time())),
    )
    _conn.commit()
    _real_index[real_key] = fake
    _fake_index[(session_id, fake)] = value

    return fake


def restore(text: str, session_id: str) -> str:
    """LLM 응답에서 가짜 값을 모두 원본으로 복원. 퍼지 매칭 포함."""
    rows = _conn.execute(
        "SELECT fake, real FROM mappings WHERE session_id=? "
        "ORDER BY LENGTH(fake) DESC",  # 긴 것부터 → 부분 매칭 오류 방지
        (session_id,),
    ).fetchall()
    if not rows:
        return text

    out = text
    for row in rows:
        fake, real = row["fake"], row["real"]

        # 정확 매칭
        if fake in out:
            out = out.replace(fake, real)
            continue

        # 퍼지 매칭: 공백·대시 변형 + 대소문자 무시 (6자 미만은 false positive 위험)
        if len(fake) < 6:
            continue

        fuzzy = _to_fuzzy_pattern(fake)
        new_out, n = fuzzy.subn(lambda _: real, out)
        if n > 0:
            out = new_out

    return out


def clear_session(session_id: str) -> None:
    """세션 종료 시 DB + 캐시 wipe."""
    rows = _conn.execute(
        "SELECT fake, real, type FROM mappings WHERE session_id=?",
        (session_id,),
    ).fetchall()
    for row in rows:
        _real_index.pop((session_id, row["real"], row["type"]), None)
        _fake_index.pop((session_id, row["fake"]), None)
    _conn.execute("DELETE FROM mappings WHERE session_id=?", (session_id,))
    _conn.commit()


def get_session_mappings(session_id: str) -> list[dict]:
    """세션 매핑 전체 반환 — TUI·디버깅용."""
    rows = _conn.execute(
        "SELECT session_id, fake, real, type, created_at "
        "FROM mappings WHERE session_id=? ORDER BY created_at",
        (session_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def debug_dump() -> None:
    """현재 DB 전체를 콘솔에 출력. 개발·디버깅용."""
    rows = _conn.execute(
        "SELECT session_id, type, real, fake, created_at FROM mappings ORDER BY session_id, created_at"
    ).fetchall()
    if not rows:
        print("[tokenizer] 저장된 매핑 없음")
        return
    print(f"[tokenizer] DB 경로: {_DB_PATH}  |  총 {len(rows)}개 매핑")
    print(f"{'session':<12} {'type':<16} {'real':<30} {'fake':<30}")
    print("-" * 90)
    for r in rows:
        print(f"{r['session_id']:<12} {r['type']:<16} {r['real'][:28]:<30} {r['fake'][:28]:<30}")

    if _DEBUG:
        print(f"\n[디버그 모드] 파일 경로: {_DB_PATH}")
        print("  → 'sqlite3 ~/agentguard_debug.db' 또는 DB Browser for SQLite 로 조회 가능")


# ── 내부 유틸 ───────────────────────────────────────────────────────

def _deterministic_seed(value: str, type_: str, session_id: str) -> int:
    """같은 (value, type_, session_id) → 항상 같은 시드."""
    h = hashlib.sha256(f"{session_id}|{type_}|{value}".encode()).digest()
    return int.from_bytes(h[:8], "big")


def _to_fuzzy_pattern(fake: str) -> re.Pattern:
    """공백·대시가 사이 어디든 가능하게 + 대소문자 무시."""
    flexible = r"[\s\-]*".join(re.escape(c) for c in fake)
    return re.compile(flexible, re.IGNORECASE)


def _rng(seed: int) -> random.Random:
    return random.Random(seed)


# ── Format-preserving 가짜 생성 ────────────────────────────────────

def _generate_fake(value: str, type_: str, session_id: str) -> str:
    seed = _deterministic_seed(value, type_, session_id)
    handler = _FAKERS.get(type_, _fake_generic)
    return handler(seed, value)


_faker_ko = Faker("ko_KR")
_faker_en = Faker("en_US")


def _fake_aws_access_key(seed: int, _: str = "") -> str:
    rng = _rng(seed)
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    return "AKIA" + "".join(rng.choices(chars, k=16))


def _fake_aws_secret(seed: int, _: str = "") -> str:
    rng = _rng(seed)
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789/+="
    return "".join(rng.choices(chars, k=40))


def _fake_github_token(seed: int, _: str = "") -> str:
    rng = _rng(seed)
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    return "ghp_" + "".join(rng.choices(chars, k=36))


def _fake_openai_key(seed: int, _: str = "") -> str:
    rng = _rng(seed)
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    return "sk-" + "".join(rng.choices(chars, k=48))


def _fake_anthropic_key(seed: int, _: str = "") -> str:
    rng = _rng(seed)
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"
    return "sk-ant-" + "".join(rng.choices(chars, k=95))


def _fake_google_api_key(seed: int, _: str = "") -> str:
    rng = _rng(seed)
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"
    return "AIza" + "".join(rng.choices(chars, k=35))


def _fake_private_key(seed: int, _: str = "") -> str:
    rng = _rng(seed)
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/="
    body_lines = ["".join(rng.choices(chars, k=64)) for _ in range(25)]
    return (
        "-----BEGIN RSA PRIVATE KEY-----\n"
        + "\n".join(body_lines)
        + "\n-----END RSA PRIVATE KEY-----"
    )


def _fake_korean_name(seed: int, _: str = "") -> str:
    Faker.seed(seed)
    return _faker_ko.name()


def _fake_korean_phone(seed: int, _: str = "") -> str:
    rng = _rng(seed)
    middle = rng.randint(2000, 9999)
    last = rng.randint(0, 9999)
    return f"010-{middle:04d}-{last:04d}"


def _fake_korean_rrn(seed: int, _: str = "") -> str:
    """체크섬 통과 + 실존 불가능한 날짜 (mm 13~19월 사용).

    실존 불가능 날짜를 사용해 진짜 시민과의 충돌을 원천 차단.
    LLM은 형식적으로 유효한 RRN으로 인식 → 답변 품질 유지.
    """
    rng = _rng(seed)
    yy = rng.randint(0, 99)
    mm = rng.randint(13, 19)   # 존재하지 않는 월 → 진짜 시민 없음
    dd = rng.randint(1, 28)
    gender = rng.choice([1, 2, 3, 4])
    serial = rng.randint(0, 99999)

    front = f"{yy:02d}{mm:02d}{dd:02d}"
    back_first6 = f"{gender}{serial:05d}"
    digits = [int(c) for c in front + back_first6]

    weights = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5]
    s = sum(d * w for d, w in zip(digits[:12], weights))
    checksum = (11 - (s % 11)) % 10

    return f"{front}-{back_first6}{checksum}"


def _fake_korean_brn(seed: int, _: str = "") -> str:
    """사업자등록번호: 체크섬 통과."""
    rng = _rng(seed)
    digits = [rng.randint(0, 9) for _ in range(9)]
    weights = [1, 3, 7, 1, 3, 7, 1, 3, 5]
    s = sum(d * w for d, w in zip(digits, weights))
    s += (digits[8] * 5) // 10
    checksum = (10 - (s % 10)) % 10
    d = digits + [checksum]
    return f"{d[0]}{d[1]}{d[2]}-{d[3]}{d[4]}-{d[5]}{d[6]}{d[7]}{d[8]}{d[9]}"


def _fake_email(seed: int, _: str = "") -> str:
    Faker.seed(seed)
    return _faker_en.email()


def _fake_generic(seed: int, value: str) -> str:
    """알 수 없는 타입 — 같은 길이의 랜덤 영숫자."""
    rng = _rng(seed)
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    return "".join(rng.choices(chars, k=len(value)))


_FAKERS: dict[str, Callable[[int, str], str]] = {
    T.AWS_ACCESS_KEY:  _fake_aws_access_key,
    T.AWS_SECRET_KEY:  _fake_aws_secret,
    T.GITHUB_TOKEN:    _fake_github_token,
    T.OPENAI_KEY:      _fake_openai_key,
    T.ANTHROPIC_KEY:   _fake_anthropic_key,
    T.GOOGLE_API_KEY:  _fake_google_api_key,
    T.PRIVATE_KEY:     _fake_private_key,
    T.KR_NAME:         _fake_korean_name,
    T.KR_PHONE:        _fake_korean_phone,
    T.KR_RRN:          _fake_korean_rrn,
    T.KR_BRN:          _fake_korean_brn,
    T.EMAIL:           _fake_email,
}
