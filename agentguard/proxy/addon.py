"""mitmproxy 진입점. 모든 로직은 pipeline.py에 위임."""
from __future__ import annotations

import os

from mitmproxy import http

from agentguard.proxy import pipeline


class ProxyCore:
    def __init__(self) -> None:
        self.session_id: str = os.environ.get("AGENTGUARD_SESSION_ID", "default")

    def request(self, flow: http.HTTPFlow) -> None:
        try:
            pipeline.process_request(flow, self.session_id)
        except Exception as e:
            from agentguard.events import emit
            emit("error", request_id=None, module="proxy.request", message=str(e))

    def response(self, flow: http.HTTPFlow) -> None:
        try:
            pipeline.process_response(flow, self.session_id)
        except Exception as e:
            from agentguard.events import emit
            emit("error", request_id=None, module="proxy.response", message=str(e))


addons = [ProxyCore()]
