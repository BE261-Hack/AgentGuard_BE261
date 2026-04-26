"""
Module C — Format-preserving Tokenizer + SQLite 매핑 저장소.

공개 인터페이스:
  tokenize(value, type_, session_id) → str    # 진짜 → 가짜, 매핑 저장
  lookup(fake, session_id) → dict | None      # 가짜 → 원본 조회 (텍스트 처리는 A 책임)
  clear_session(session_id) → None            # 세션 매핑 삭제
  get_session_mappings(session_id) → list     # 세션 매핑 전체 조회 (TUI용)

설계:
  - C는 저장/조회만 담당. 텍스트 파싱·재조립은 A 책임.
  - tokenize(): 진짜값 → 가짜값 생성 + DB 저장
  - lookup(): A가 찾은 가짜값 하나를 원본으로 역조회
  - SQLite :memory: — 프로그램 종료 시 자동 휘발
  - 인-메모리 캐시 dict — 반복 DB 쿼리 방지
"""
from __future__ import annotations

import hashlib
import hmac as _hmac
import random
import sqlite3
import time
from collections.abc import Callable

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from faker import Faker

from agentguard import types as T

import os as _os

# ── 암호화 키 ────────────────────────────────────────────────────────
# 프로그램 실행마다 새 키 생성 (ephemeral).
# AGENTGUARD_SECRET_KEY 환경변수로 고정 키 사용 가능 (32바이트 hex).
_SECRET_KEY: bytes = (
    bytes.fromhex(_os.environ["AGENTGUARD_SECRET_KEY"])
    if "AGENTGUARD_SECRET_KEY" in _os.environ
    else AESGCM.generate_key(bit_length=256)
)
_aesgcm = AESGCM(_SECRET_KEY)


def _encrypt(plaintext: str) -> tuple[bytes, bytes]:
    """AES-256-GCM 암호화. (ciphertext, nonce) 반환."""
    nonce = _os.urandom(12)
    ct = _aesgcm.encrypt(nonce, plaintext.encode(), None)
    return ct, nonce


def _decrypt(ciphertext: bytes, nonce: bytes) -> str:
    """AES-256-GCM 복호화. plaintext 반환."""
    return _aesgcm.decrypt(nonce, ciphertext, None).decode()


def _real_hash(value: str) -> str:
    """HMAC-SHA256(real, key) — 암호화 상태에서도 real 기반 조회 가능."""
    return _hmac.new(_SECRET_KEY[:32], value.encode(), digestmod="sha256").hexdigest()


# ── DB 설정 ─────────────────────────────────────────────────────────
# 기본값: ":memory:" → RAM에서만 동작, 프로그램 종료 시 자동 휘발.
# 디버그: AGENTGUARD_DEBUG_DB=1 → 파일 저장 (real은 암호화되어 있음).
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
            real_enc   BLOB    NOT NULL,
            nonce      BLOB    NOT NULL,
            real_hash  TEXT    NOT NULL,
            type       TEXT    NOT NULL,
            created_at INTEGER NOT NULL,
            PRIMARY KEY (session_id, fake)
        );
        CREATE INDEX IF NOT EXISTS idx_real_hash
            ON mappings (session_id, real_hash, type);
        CREATE INDEX IF NOT EXISTS idx_fake
            ON mappings (session_id, fake);
    """)
    conn.commit()


_conn = _get_conn()
_init_db(_conn)

# 프로그램 실행마다 새로 생성 → 같은 real이라도 실행마다 다른 fake
_RUNTIME_SALT = _os.urandom(8).hex()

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

    # 2. DB 조회 (real_hash로 조회 — real은 암호화되어 있음)
    rh = _real_hash(value)
    row = _conn.execute(
        "SELECT fake FROM mappings WHERE session_id=? AND real_hash=? AND type=?",
        (session_id, rh, type_),
    ).fetchone()
    if row:
        fake = row["fake"]
        _real_index[real_key] = fake
        _fake_index[(session_id, fake)] = value
        return fake

    # 3. 신규 생성
    fake = _generate_fake(value, type_, session_id)

    # 4. DB + 캐시 저장 (real 암호화)
    real_enc, nonce = _encrypt(value)
    _conn.execute(
        "INSERT OR IGNORE INTO mappings (session_id, fake, real_enc, nonce, real_hash, type, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (session_id, fake, real_enc, nonce, rh, type_, int(time.time())),
    )
    _conn.commit()
    _real_index[real_key] = fake
    _fake_index[(session_id, fake)] = value

    return fake


def lookup(fake: str, session_id: str) -> dict | None:
    """가짜값 하나를 원본으로 역조회.

    A가 LLM 응답에서 가짜값을 발견했을 때 호출.
    텍스트 치환은 A가 직접 처리.

    Returns:
        {"real": str, "type": str}  — 매핑 존재 시
        None                        — 매핑 없을 시
    """
    # 캐시 우선
    real = _fake_index.get((session_id, fake))
    if real is not None:
        row = _conn.execute(
            "SELECT type FROM mappings WHERE session_id=? AND fake=?",
            (session_id, fake),
        ).fetchone()
        return {"real": real, "type": row["type"]} if row else None

    # DB 조회 (real 복호화)
    row = _conn.execute(
        "SELECT real_enc, nonce, type FROM mappings WHERE session_id=? AND fake=?",
        (session_id, fake),
    ).fetchone()
    if row:
        real = _decrypt(row["real_enc"], row["nonce"])
        _fake_index[(session_id, fake)] = real
        return {"real": real, "type": row["type"]}

    return None


def tokenize_batch(items: list[dict], session_id: str) -> list[dict]:
    """민감정보 여러 개를 한 번에 처리. 단일 DB 트랜잭션.

    Args:
        items:      [{"value": str, "type_": str}, ...]
        session_id: 세션 식별자

    Returns:
        [{"value": str, "type_": str, "fake": str}, ...]  입력 순서 그대로
    """
    now = int(time.time())
    results: list[dict] = []
    new_rows: list[tuple] = []

    for item in items:
        value, type_ = item["value"], item["type_"]
        real_key = (session_id, value, type_)

        # 캐시 히트
        if real_key in _real_index:
            results.append({"value": value, "type_": type_, "fake": _real_index[real_key]})
            continue

        # DB 조회 (real_hash로 조회)
        rh = _real_hash(value)
        row = _conn.execute(
            "SELECT fake FROM mappings WHERE session_id=? AND real_hash=? AND type=?",
            (session_id, rh, type_),
        ).fetchone()
        if row:
            fake = row["fake"]
            _real_index[real_key] = fake
            _fake_index[(session_id, fake)] = value
            results.append({"value": value, "type_": type_, "fake": fake})
            continue

        # 신규 생성
        fake = _generate_fake(value, type_, session_id)
        real_enc, nonce = _encrypt(value)
        _real_index[real_key] = fake
        _fake_index[(session_id, fake)] = value
        new_rows.append((session_id, fake, real_enc, nonce, rh, type_, now))
        results.append({"value": value, "type_": type_, "fake": fake})

    # 신규 항목만 일괄 INSERT (단일 트랜잭션)
    if new_rows:
        _conn.executemany(
            "INSERT OR IGNORE INTO mappings (session_id, fake, real_enc, nonce, real_hash, type, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            new_rows,
        )
        _conn.commit()

    return results


def lookup_batch(fakes: list[str], session_id: str) -> list[dict]:
    """가짜값 여러 개를 한 번에 역조회.

    Args:
        fakes:      ["fake1", "fake2", ...]
        session_id: 세션 식별자

    Returns:
        [{"fake": str, "real": str, "type": str}, ...]
        매핑이 없는 fake는 결과에서 제외.
    """
    results: list[dict] = []
    missing: list[str] = []

    # 캐시에서 먼저 처리
    for fake in fakes:
        real = _fake_index.get((session_id, fake))
        if real is not None:
            row = _conn.execute(
                "SELECT type FROM mappings WHERE session_id=? AND fake=?",
                (session_id, fake),
            ).fetchone()
            if row:
                results.append({"fake": fake, "real": real, "type": row["type"]})
        else:
            missing.append(fake)

    # 캐시 미스 → DB에서 일괄 조회 (real 복호화)
    if missing:
        placeholders = ",".join("?" * len(missing))
        rows = _conn.execute(
            f"SELECT fake, real_enc, nonce, type FROM mappings "
            f"WHERE session_id=? AND fake IN ({placeholders})",
            [session_id, *missing],
        ).fetchall()
        for row in rows:
            real = _decrypt(row["real_enc"], row["nonce"])
            _fake_index[(session_id, row["fake"])] = real
            results.append({"fake": row["fake"], "real": real, "type": row["type"]})

    return results


def clear_session(session_id: str) -> None:
    """세션 종료 시 DB + 캐시 wipe."""
    for key in [k for k in _real_index if k[0] == session_id]:
        del _real_index[key]
    for key in [k for k in _fake_index if k[0] == session_id]:
        del _fake_index[key]
    _conn.execute("DELETE FROM mappings WHERE session_id=?", (session_id,))
    _conn.commit()


def get_session_mappings(session_id: str) -> list[dict]:
    """세션 매핑 전체 반환 — TUI·디버깅용."""
    rows = _conn.execute(
        "SELECT session_id, fake, real_enc, nonce, type, created_at "
        "FROM mappings WHERE session_id=? ORDER BY created_at",
        (session_id,),
    ).fetchall()
    return [
        {
            "session_id": row["session_id"],
            "fake": row["fake"],
            "real": _decrypt(row["real_enc"], row["nonce"]),
            "type": row["type"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def restore_all_in_session(session_id: str) -> list[dict]:
    """pipeline._restore_text용 — 세션 전체 fake→real 매핑 반환."""
    return get_session_mappings(session_id)


def debug_dump() -> None:
    """현재 DB 전체를 콘솔에 출력. 개발·디버깅용."""
    rows = _conn.execute(
        "SELECT session_id, type, real_enc, nonce, fake, created_at FROM mappings ORDER BY session_id, created_at"
    ).fetchall()
    if not rows:
        print("[tokenizer] 저장된 매핑 없음")
        return
    print(f"[tokenizer] DB 경로: {_DB_PATH}  |  총 {len(rows)}개 매핑")
    print(f"{'session':<12} {'type':<16} {'real':<30} {'fake':<30}")
    print("-" * 90)
    for r in rows:
        real = _decrypt(r["real_enc"], r["nonce"])
        print(f"{r['session_id']:<12} {r['type']:<16} {real[:28]:<30} {r['fake'][:28]:<30}")

    if _DEBUG:
        print(f"\n[디버그 모드] 파일 경로: {_DB_PATH}")
        print("  → 'sqlite3 ~/agentguard_debug.db' 또는 DB Browser for SQLite 로 조회 가능")


# ── 내부 유틸 ───────────────────────────────────────────────────────

def _deterministic_seed(value: str, type_: str, session_id: str) -> int:
    """실행마다 다른 fake, 같은 실행 내 같은 값은 항상 같은 fake."""
    h = hashlib.sha256(f"{_RUNTIME_SALT}|{session_id}|{type_}|{value}".encode()).digest()
    return int.from_bytes(h[:8], "big")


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
