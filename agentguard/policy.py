"""Server tool 정책. 경고만 emit — 차단/제거 없음."""
from __future__ import annotations

import os
from agentguard.events import emit

WATCHED_SERVER_TOOLS = {"web_search", "web_fetch", "code_execution", "memory", "tool_search"}


def _parse_env_types(env_var: str, default: str) -> frozenset[str]:
    raw = os.environ.get(env_var, default)
    if not raw.strip():
        return frozenset()
    return frozenset(t.strip() for t in raw.split(",") if t.strip())


_DEFAULT_HARD = (
    "AWS_ACCESS_KEY,AWS_SECRET_KEY,OPENAI_KEY,ANTHROPIC_KEY,"
    "GOOGLE_API_KEY,GITHUB_TOKEN,KR_RRN,KR_BRN,PRIVATE_KEY,"
    "GENERIC_API_KEY,CREDIT_CARD,KR_KAKAO_KEY,KR_NAVER_KEY"
)
HARD_TYPES: frozenset[str] = _parse_env_types("AGENTGUARD_HARD_TYPES", _DEFAULT_HARD)
WARN_TYPES: frozenset[str] = _parse_env_types(
    "AGENTGUARD_WARN_TYPES", "KR_NAME,KR_PHONE,EMAIL,IP_ADDRESS,URL"
)


def find_server_tools(body: dict) -> list[str]:
    out: list[str] = []
    for tool in body.get("tools", []):
        if not isinstance(tool, dict):
            continue
        name = tool.get("name", "")
        type_str = tool.get("type", "")
        if name in WATCHED_SERVER_TOOLS:
            out.append(name)
            continue
        for watched in WATCHED_SERVER_TOOLS:
            if type_str.startswith(watched):
                out.append(watched)
                break
    return out


def check_and_warn(body: dict, detected_types: set[str], request_id: str) -> None:
    if not detected_types:
        return
    server_tools = find_server_tools(body)
    if not server_tools:
        return

    if detected_types & HARD_TYPES:
        severity = "critical"
        message = (
            f"시크릿류({', '.join(sorted(detected_types & HARD_TYPES))})가 "
            f"server tool({', '.join(server_tools)})과 함께 사용됩니다."
        )
    else:
        severity = "warning"
        message = (
            f"PII({', '.join(sorted(detected_types & WARN_TYPES))})가 "
            f"server tool({', '.join(server_tools)})과 함께 사용됩니다."
        )

    emit(
        "server_tool_warning",
        request_id=request_id,
        severity=severity,
        tools=server_tools,
        types=sorted(detected_types),
        message=message,
    )


def get_classification_summary() -> dict:
    return {
        "hard_types": sorted(HARD_TYPES),
        "warn_types": sorted(WARN_TYPES),
        "watched_server_tools": sorted(WATCHED_SERVER_TOOLS),
    }
