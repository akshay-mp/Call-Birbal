#!/usr/bin/env bash
set -euo pipefail

VERSION="${1:-v1}"
APP_NAME="birbal-backend-${VERSION}"
SECRET_NAME="${MODAL_SECRET_NAME:-birbal-secrets}"

if [[ ! -f .env ]]; then
  echo "ERROR: .env not found in $(pwd)" >&2
  exit 1
fi

# Read .env and build modal secret args without printing secret values.
SECRET_ARGS=()
HAS_TOOL_KEY=0
HAS_ADMIN_KEY=0
HAS_SARVAM_KEY=0
HAS_SEARCH_KEY=0

while IFS= read -r line || [[ -n "$line" ]]; do
  [[ -z "$line" || "$line" =~ ^[[:space:]]*# ]] && continue
  key="${line%%=*}"
  val="${line#*=}"
  key="$(echo "$key" | xargs)"
  val="${val%\"}"
  val="${val#\"}"
  val="${val%\'}"
  val="${val#\'}"
  if [[ -n "$key" && -n "$val" ]]; then
    SECRET_ARGS+=("${key}=${val}")
    [[ "$key" == "TOOL_API_KEY" ]] && HAS_TOOL_KEY=1
    [[ "$key" == "ADMIN_API_KEY" ]] && HAS_ADMIN_KEY=1
    [[ "$key" == "SARVAM_API_KEY" ]] && HAS_SARVAM_KEY=1
    [[ "$key" == "TAVILY_API_KEY" || "$key" == "SERPER_API_KEY" ]] && HAS_SEARCH_KEY=1
  fi
done < .env

if [[ "$HAS_TOOL_KEY" -eq 0 || "$HAS_ADMIN_KEY" -eq 0 || "$HAS_SARVAM_KEY" -eq 0 || "$HAS_SEARCH_KEY" -eq 0 ]]; then
  echo "ERROR: Missing required keys in .env before deploy:" >&2
  [[ "$HAS_TOOL_KEY" -eq 0 ]] && echo "  - TOOL_API_KEY" >&2
  [[ "$HAS_ADMIN_KEY" -eq 0 ]] && echo "  - ADMIN_API_KEY" >&2
  [[ "$HAS_SARVAM_KEY" -eq 0 ]] && echo "  - SARVAM_API_KEY" >&2
  [[ "$HAS_SEARCH_KEY" -eq 0 ]] && echo "  - TAVILY_API_KEY or SERPER_API_KEY" >&2
  exit 1
fi

echo "Syncing secret '${SECRET_NAME}' to Modal..."
uv run modal secret create --force "$SECRET_NAME" "${SECRET_ARGS[@]}" >/dev/null

echo "Deploying Modal app '${APP_NAME}'..."
MODAL_APP_NAME="$APP_NAME" MODAL_SECRET_NAME="$SECRET_NAME" uv run modal deploy modal_app.py

TS="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "${TS} version=${VERSION} app=${APP_NAME} secret=${SECRET_NAME}" >> deployments.log

echo ""
echo "Logged deployment to deployments.log."
echo "Next steps:"
echo "  1. uv run python -m scripts.seed_demo --base-url <deployed-url>"
echo "  2. uv run python -m scripts.smoke_test --base-url <deployed-url>"
