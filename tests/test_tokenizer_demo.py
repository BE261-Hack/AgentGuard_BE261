"""
Module C 데이터 흐름 데모 테스트.

A → C 요청 / C → A 반환 / SQLite 저장 내용을 눈으로 확인.
"""
from __future__ import annotations

import pytest
from agentguard import tokenizer, types as T


@pytest.fixture(autouse=True)
def reset():
    yield
    tokenizer.clear_session("session_abc123")
    tokenizer.clear_session("session_xyz999")
    tokenizer._real_index.clear()
    tokenizer._fake_index.clear()


# ────────────────────────────────────────────────────────────────────
# 1. A → C 인터페이스 타입 확인
# ────────────────────────────────────────────────────────────────────
def test_tokenize_interface():
    """
    A → C (tokenize):
      입력: value: str, type_: str, session_id: str
      출력: fake: str

    A → C (lookup):
      입력: fake: str, session_id: str
      출력: {"real": str, "type": str} | None
    """
    fake: str = tokenizer.tokenize(
        "AKIAIOSFODNN7EXAMPLE",   # value
        T.AWS_ACCESS_KEY,          # type_
        "session_abc123",          # session_id
    )

    result: dict | None = tokenizer.lookup(fake, "session_abc123")

    print(f"\n[tokenize 반환] {fake!r}")
    print(f"[lookup 반환]   {result}")

    assert isinstance(fake, str)
    assert result == {"real": "AKIAIOSFODNN7EXAMPLE", "type": T.AWS_ACCESS_KEY}


# ────────────────────────────────────────────────────────────────────
# 2. SQLite 스키마
# ────────────────────────────────────────────────────────────────────
def test_sqlite_schema():
    cursor = tokenizer._conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='table'"
    )
    tables = cursor.fetchall()

    print("\n[SQLite 스키마]")
    for t in tables:
        print(f"  {t['sql']}")

    assert any(t["name"] == "mappings" for t in tables)


# ────────────────────────────────────────────────────────────────────
# 3. 실제 시나리오 — A/C 역할 분리 흐름
# ────────────────────────────────────────────────────────────────────
def test_full_flow_with_role_separation():
    """
    역할 분리:
      A: 텍스트 파싱, 가짜값 탐지, 치환, 재조립
      C: tokenize (저장), lookup (조회)
    """
    session_id = "session_abc123"

    # ── [A 담당] B 탐지 결과 순회 → C에 tokenize 요청 ──
    detections = [
        {"type": T.KR_NAME,  "value": "김민수",         "start": 0,  "end": 3},
        {"type": T.KR_PHONE, "value": "010-1234-5678",  "start": 8,  "end": 21},
        {"type": T.KR_RRN,   "value": "900101-1234567", "start": 25, "end": 38},
    ]
    original_text = "김민수 연락처 010-1234-5678 주민번호 900101-1234567"

    print(f"\n[원본 텍스트]\n  {original_text!r}")

    # A가 뒤에서부터 치환 (index 안 밀리게)
    fake_map: dict[str, str] = {}
    masked = original_text
    for d in sorted(detections, key=lambda x: x["start"], reverse=True):
        fake = tokenizer.tokenize(d["value"], d["type"], session_id)  # C 호출
        fake_map[fake] = d["value"]
        masked = masked[:d["start"]] + fake + masked[d["end"]:]
        print(f"  [{d['type']}] {d['value']!r} → {fake!r}")

    print(f"\n[LLM 전송 텍스트]\n  {masked!r}")

    # ── DB 저장 상태 ──
    rows = tokenizer.get_session_mappings(session_id)
    print(f"\n[SQLite mappings — {len(rows)}개 row]")
    print(f"  {'type':<12} {'real':<22} {'fake'}")
    print(f"  {'-'*60}")
    for r in rows:
        print(f"  {r['type']:<12} {r['real']:<22} {r['fake']}")

    # ── [A 담당] LLM 응답에서 가짜값 발견 → C에 lookup 요청 ──
    llm_response = f"안녕하세요, {masked.split()[0]}님께 메일을 보내드리겠습니다."
    print(f"\n[LLM 응답]\n  {llm_response!r}")

    # A가 직접 텍스트 치환 (C는 조회만)
    restored = llm_response
    for fake_val in sorted(fake_map, key=len, reverse=True):
        result = tokenizer.lookup(fake_val, session_id)   # C 호출
        if result and fake_val in restored:
            restored = restored.replace(fake_val, result["real"])
            print(f"  lookup({fake_val!r}) → {result}")

    print(f"\n[A가 재조립한 최종 텍스트]\n  {restored!r}")

    assert "김민수" in restored
    assert len(rows) == 3


# ────────────────────────────────────────────────────────────────────
# 4. lookup — 매핑 없을 때 None 반환
# ────────────────────────────────────────────────────────────────────
def test_lookup_returns_none_for_unknown():
    result = tokenizer.lookup("AKIA_NOT_EXIST", "session_abc123")
    print(f"\n[존재하지 않는 fake lookup] → {result}")
    assert result is None


# ────────────────────────────────────────────────────────────────────
# 5. 재등장 — DB write 없이 캐시 반환
# ────────────────────────────────────────────────────────────────────
def test_reuse_no_duplicate_write():
    fake1 = tokenizer.tokenize("김민수", T.KR_NAME, "session_abc123")
    fake2 = tokenizer.tokenize("김민수", T.KR_NAME, "session_abc123")
    rows = tokenizer.get_session_mappings("session_abc123")

    print(f"\n[1차] {fake1!r}")
    print(f"[2차] {fake2!r}  ← 동일")
    print(f"[DB row 수] {len(rows)}  ← 중복 없음")

    assert fake1 == fake2
    assert len(rows) == 1


# ────────────────────────────────────────────────────────────────────
# 6. 세션 격리
# ────────────────────────────────────────────────────────────────────
def test_session_isolation():
    fake_s1 = tokenizer.tokenize("김민수", T.KR_NAME, "session_abc123")
    fake_s2 = tokenizer.tokenize("김민수", T.KR_NAME, "session_xyz999")

    result = tokenizer.lookup(fake_s1, "session_xyz999")  # 다른 세션으로 조회

    print(f"\n[세션1] 김민수 → {fake_s1!r}")
    print(f"[세션2] 김민수 → {fake_s2!r}")
    print(f"[세션2에서 세션1 fake 조회] → {result}  ← None")

    assert fake_s1 != fake_s2
    assert result is None
