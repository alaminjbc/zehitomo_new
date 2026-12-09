#!/usr/bin/env bash
# Run one command through the saved proxy. Without this script, Chrome connects directly.
#
#   ./scripts/with_proxy.sh python combination_creation/ui_server.py
#   ./scripts/with_proxy.sh python login_profile.py alamin
#   ./scripts/with_proxy.sh ./scripts/run_rotate.sh
#
# The address is SAVED_PROXY_URL in .env. The app does not read that name.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ $# -lt 1 || "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  cat <<'EOF'
Usage: ./scripts/with_proxy.sh <command> [args...]

Connects that command through SAVED_PROXY_URL from .env.
A normal start, without this script, connects directly.

  ./scripts/with_proxy.sh python combination_creation/ui_server.py
  ./scripts/with_proxy.sh python login_profile.py alamin
  ./scripts/with_proxy.sh ./scripts/run_rotate.sh
EOF
  exit 0
fi

saved=""
while IFS= read -r line || [[ -n "$line" ]]; do
  case "$line" in
    \#*) ;;
    SAVED_PROXY_URL=*) saved="${line#SAVED_PROXY_URL=}" ;;
  esac
done < "$ROOT/.env"

saved="${saved#"${saved%%[![:space:]]*}"}"
saved="${saved%"${saved##*[![:space:]]}"}"
saved="${saved#\"}"
saved="${saved%\"}"
saved="${saved#\'}"
saved="${saved%\'}"

if [[ -z "$saved" ]]; then
  echo "SAVED_PROXY_URL is missing in .env" >&2
  exit 1
fi

export PROXY_URL="$saved"
host="${saved##*@}"
echo "Proxy on : ${host}"
exec "$@"
