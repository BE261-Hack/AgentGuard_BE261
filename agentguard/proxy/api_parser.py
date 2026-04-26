"""Anthropic /v1/messages JSON 본문에서 텍스트 필드 추출·주입."""
from __future__ import annotations

from typing import Any
from mitmproxy import http

from agentguard.types import PROVIDER_ANTHROPIC

JsonPath = list[str | int]

_PROVIDER_HOSTS: dict[str, str] = {
    "api.anthropic.com": PROVIDER_ANTHROPIC,
}

# reverse mode에서는 host가 localhost가 됨 → path만으로 Anthropic 식별
_LOCAL_HOSTS = {"localhost", "127.0.0.1"}


def identify_api(request: http.Request) -> str | None:
    host = request.pretty_host
    # forward proxy: 진짜 호스트
    provider = _PROVIDER_HOSTS.get(host)
    # reverse proxy: localhost로 들어오므로 path 기반 추론
    if provider is None and host in _LOCAL_HOSTS:
        if request.path.startswith("/v1/messages"):
            return PROVIDER_ANTHROPIC
        return None
    if not provider:
        return None
    if provider == PROVIDER_ANTHROPIC and not request.path.startswith("/v1/messages"):
        return None
    return provider


def extract_request_texts(body: dict, api: str) -> list[tuple[JsonPath, str]]:
    if api == PROVIDER_ANTHROPIC:
        return _extract_anthropic_request(body)
    return []


def extract_response_texts(body: dict, api: str) -> list[tuple[JsonPath, str]]:
    if api == PROVIDER_ANTHROPIC:
        return _extract_anthropic_response(body)
    return []


def set_by_path(body: dict, path: JsonPath, value: str) -> None:
    obj: Any = body
    for key in path[:-1]:
        obj = obj[key]
    obj[path[-1]] = value


def _extract_anthropic_request(body: dict) -> list[tuple[JsonPath, str]]:
    out: list[tuple[JsonPath, str]] = []

    sys_field = body.get("system")
    if isinstance(sys_field, str):
        out.append((["system"], sys_field))
    elif isinstance(sys_field, list):
        for i, blk in enumerate(sys_field):
            if isinstance(blk, dict) and blk.get("type") == "text":
                out.append((["system", i, "text"], blk.get("text", "")))

    for mi, msg in enumerate(body.get("messages", [])):
        content = msg.get("content")

        if isinstance(content, str):
            out.append((["messages", mi, "content"], content))
            continue

        if not isinstance(content, list):
            continue

        for ci, blk in enumerate(content):
            if not isinstance(blk, dict):
                continue
            btype = blk.get("type")

            if btype == "text":
                out.append((["messages", mi, "content", ci, "text"], blk.get("text", "")))

            elif btype == "tool_result":
                tr_content = blk.get("content")
                if isinstance(tr_content, str):
                    out.append((["messages", mi, "content", ci, "content"], tr_content))
                elif isinstance(tr_content, list):
                    for ti, tblk in enumerate(tr_content):
                        if isinstance(tblk, dict) and tblk.get("type") == "text":
                            out.append((
                                ["messages", mi, "content", ci, "content", ti, "text"],
                                tblk.get("text", ""),
                            ))

            elif btype == "tool_use":
                tu_input = blk.get("input")
                if isinstance(tu_input, dict):
                    for k, v in tu_input.items():
                        if isinstance(v, str):
                            out.append((["messages", mi, "content", ci, "input", k], v))

    return out


def _extract_anthropic_response(body: dict) -> list[tuple[JsonPath, str]]:
    out: list[tuple[JsonPath, str]] = []
    for i, blk in enumerate(body.get("content", [])):
        if not isinstance(blk, dict):
            continue
        btype = blk.get("type")

        if btype == "text":
            out.append((["content", i, "text"], blk.get("text", "")))

        elif btype == "tool_use":
            tu_input = blk.get("input")
            if isinstance(tu_input, dict):
                for k, v in tu_input.items():
                    if isinstance(v, str):
                        out.append((["content", i, "input", k], v))

    return out
