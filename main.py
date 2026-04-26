"""AgentGuard CLI 진입점.

실행:
    uv run python main.py

종료: Ctrl+C
"""
from __future__ import annotations

import asyncio
import os
import uuid


async def _run_proxy(session_id: str) -> None:
    from mitmproxy import options
    from mitmproxy.tools.dump import DumpMaster
    from agentguard.proxy.addon import ProxyCore

    # 기본 reverse 모드: claude code의 native fetch가 HTTPS_PROXY를 무시하므로
    # ANTHROPIC_BASE_URL=http://localhost:8080 → reverse upstream → api.anthropic.com
    mode = os.environ.get("AGENTGUARD_MODE", "reverse")
    opts = options.Options(listen_host="127.0.0.1", listen_port=8080)
    if mode == "reverse":
        opts.update(mode=["reverse:https://api.anthropic.com"])

    master = DumpMaster(opts, with_termlog=False, with_dumper=False)
    master.addons.add(ProxyCore())
    try:
        await master.run()
    except asyncio.CancelledError:
        master.shutdown()


async def _run() -> None:
    session_id = uuid.uuid4().hex[:8]
    os.environ["AGENTGUARD_SESSION_ID"] = session_id

    from agentguard.tui import run_tui

    proxy_task = asyncio.create_task(_run_proxy(session_id))

    try:
        await run_tui(session_id)
    finally:
        proxy_task.cancel()
        try:
            await proxy_task
        except asyncio.CancelledError:
            pass


def main() -> None:
    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
