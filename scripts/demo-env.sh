#!/usr/bin/env bash
# AgentGuard 시연용 환경변수 설정.
# claude 띄울 셸에서: source scripts/demo-env.sh
PORT="${AGENTGUARD_PORT:-8080}"

# 이전 시도 잔재 제거 (forward proxy 시도 등)
unset NODE_OPTIONS HTTPS_PROXY HTTP_PROXY \
      GLOBAL_AGENT_HTTPS_PROXY GLOBAL_AGENT_HTTP_PROXY

# claude code의 native fetch는 HTTPS_PROXY를 무시하므로
# ANTHROPIC_BASE_URL로 reverse proxy를 직접 가리킴.
export ANTHROPIC_BASE_URL="http://localhost:${PORT}"

echo "[demo-env] ANTHROPIC_BASE_URL=${ANTHROPIC_BASE_URL}"
echo "[demo-env]   이제 'claude' 실행하세요."
