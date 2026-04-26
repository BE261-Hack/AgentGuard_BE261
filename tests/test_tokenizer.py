"""Module C — Tokenizer 테스트."""
from __future__ import annotations

import re
import pytest

from agentguard import tokenizer
from agentguard import types as T


@pytest.fixture(autouse=True)
def clean_session():
    """각 테스트마다 세션 데이터 초기화."""
    yield
    tokenizer.clear_session("s1")
    tokenizer.clear_session("s2")
    tokenizer._real_index.clear()
    tokenizer._fake_index.clear()


# ── 포맷 보존 ────────────────────────────────────────────────────────

class TestFormatPreserving:
    def test_aws_access_key_format(self):
        fake = tokenizer.tokenize("AKIAIOSFODNN7EXAMPLE", T.AWS_ACCESS_KEY, "s1")
        assert re.match(r"AKIA[A-Z0-9]{16}$", fake)
        assert len(fake) == 20

    def test_aws_secret_length(self):
        fake = tokenizer.tokenize("wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", T.AWS_SECRET_KEY, "s1")
        assert len(fake) == 40

    def test_github_token_prefix(self):
        fake = tokenizer.tokenize("ghp_" + "A" * 36, T.GITHUB_TOKEN, "s1")
        assert fake.startswith("ghp_")
        assert len(fake) == 40

    def test_openai_key_prefix(self):
        fake = tokenizer.tokenize("sk-" + "A" * 48, T.OPENAI_KEY, "s1")
        assert fake.startswith("sk-")
        assert len(fake) == 51

    def test_anthropic_key_prefix(self):
        fake = tokenizer.tokenize("sk-ant-" + "A" * 95, T.ANTHROPIC_KEY, "s1")
        assert fake.startswith("sk-ant-")
        assert len(fake) == 102

    def test_google_api_key_prefix(self):
        fake = tokenizer.tokenize("AIza" + "A" * 35, T.GOOGLE_API_KEY, "s1")
        assert fake.startswith("AIza")
        assert len(fake) == 39

    def test_korean_phone_format(self):
        fake = tokenizer.tokenize("010-1234-5678", T.KR_PHONE, "s1")
        assert re.match(r"010-\d{4}-\d{4}$", fake)

    def test_korean_name_hangul(self):
        fake = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        assert all("가" <= c <= "힯" for c in fake)
        assert 2 <= len(fake) <= 4

    def test_private_key_pem_wrapper(self):
        fake = tokenizer.tokenize(
            "-----BEGIN RSA PRIVATE KEY-----\nfoo\n-----END RSA PRIVATE KEY-----",
            T.PRIVATE_KEY, "s1",
        )
        assert "-----BEGIN RSA PRIVATE KEY-----" in fake
        assert "-----END RSA PRIVATE KEY-----" in fake

    def test_generic_same_length(self):
        original = "UNKNOWNVALUE12345"
        fake = tokenizer.tokenize(original, T.GENERIC_API_KEY, "s1")
        assert len(fake) == len(original)


# ── RRN 합성 검증 ────────────────────────────────────────────────────

class TestRRNSynthesis:
    def test_checksum_valid(self):
        """100개 생성 → 모두 체크섬 통과."""
        from agentguard.tokenizer import _fake_korean_rrn
        for seed in range(100):
            rrn = _fake_korean_rrn(seed)
            digits = [int(c) for c in rrn if c.isdigit()]
            assert len(digits) == 13
            weights = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5]
            s = sum(d * w for d, w in zip(digits[:12], weights))
            expected = (11 - (s % 11)) % 10
            assert digits[12] == expected, f"seed={seed}: {rrn} 체크섬 실패"

    def test_mm_in_invalid_range(self):
        """월(mm)이 13~19 → 실존 불가능한 날짜."""
        from agentguard.tokenizer import _fake_korean_rrn
        for seed in range(100):
            rrn = _fake_korean_rrn(seed)
            mm = int(rrn[2:4])
            assert 13 <= mm <= 19, f"seed={seed}: mm={mm} 실존 가능"

    def test_deterministic(self):
        from agentguard.tokenizer import _fake_korean_rrn
        for seed in range(20):
            assert _fake_korean_rrn(seed) == _fake_korean_rrn(seed)


# ── BRN 합성 검증 ────────────────────────────────────────────────────

class TestBRNSynthesis:
    def test_checksum_valid(self):
        from agentguard.tokenizer import _fake_korean_brn
        for seed in range(50):
            brn = _fake_korean_brn(seed)
            digits = [int(c) for c in brn if c.isdigit()]
            assert len(digits) == 10
            weights = [1, 3, 7, 1, 3, 7, 1, 3, 5]
            s = sum(d * w for d, w in zip(digits[:9], weights))
            s += (digits[8] * 5) // 10
            expected = (10 - (s % 10)) % 10
            assert digits[9] == expected, f"seed={seed}: {brn} 체크섬 실패"


# ── 결정성 ──────────────────────────────────────────────────────────

class TestDeterminism:
    def test_same_input_same_output(self):
        """캐시 비운 후 재호출해도 같은 결과."""
        f1 = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        tokenizer.clear_session("s1")
        tokenizer._real_index.clear()
        tokenizer._fake_index.clear()
        f2 = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        assert f1 == f2

    def test_different_session_different_output(self):
        f1 = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        f2 = tokenizer.tokenize("김민수", T.KR_NAME, "s2")
        assert f1 != f2


# ── 멀티턴 일관성 ────────────────────────────────────────────────────

class TestMultiTurnConsistency:
    def test_reuse_within_session(self):
        f1 = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        f2 = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        assert f1 == f2

    def test_db_persists_across_cache_clear(self):
        """캐시를 비워도 DB에서 같은 가짜값을 복원."""
        f1 = tokenizer.tokenize("AKIAIOSFODNN7EXAMPLE", T.AWS_ACCESS_KEY, "s1")
        tokenizer._real_index.clear()
        tokenizer._fake_index.clear()
        f2 = tokenizer.tokenize("AKIAIOSFODNN7EXAMPLE", T.AWS_ACCESS_KEY, "s1")
        assert f1 == f2


# ── Restore ──────────────────────────────────────────────────────────

class TestRestore:
    def test_exact_match(self):
        fake = tokenizer.tokenize("AKIAIOSFODNN7EXAMPLE", T.AWS_ACCESS_KEY, "s1")
        text = f"이 키로 배포해줘: {fake}"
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
        restored = tokenizer.restore(fake, "s2")
        assert restored == fake  # 다른 세션 → 변경 없음

    def test_no_mapping_returns_text_as_is(self):
        restored = tokenizer.restore("아무 변환도 없어야 함", "empty_session")
        assert restored == "아무 변환도 없어야 함"

    def test_multiple_tokens_restored(self):
        name_fake = tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        phone_fake = tokenizer.tokenize("010-1234-5678", T.KR_PHONE, "s1")
        text = f"{name_fake}님의 번호는 {phone_fake}입니다."
        restored = tokenizer.restore(text, "s1")
        assert "김민수" in restored
        assert "010-1234-5678" in restored

    def test_fuzzy_match_with_inserted_space(self):
        fake = tokenizer.tokenize("AKIAIOSFODNN7EXAMPLE", T.AWS_ACCESS_KEY, "s1")
        spaced = fake[:10] + " " + fake[10:]
        restored = tokenizer.restore(spaced, "s1")
        assert "AKIAIOSFODNN7EXAMPLE" in restored


# ── 세션 격리 + 정리 ─────────────────────────────────────────────────

class TestSessionIsolation:
    def test_clear_session_removes_db_rows(self):
        tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        tokenizer.clear_session("s1")
        rows = tokenizer.get_session_mappings("s1")
        assert rows == []

    def test_get_session_mappings_returns_all(self):
        tokenizer.tokenize("김민수", T.KR_NAME, "s1")
        tokenizer.tokenize("010-1234-5678", T.KR_PHONE, "s1")
        rows = tokenizer.get_session_mappings("s1")
        assert len(rows) == 2
        types = {r["type"] for r in rows}
        assert T.KR_NAME in types
        assert T.KR_PHONE in types
