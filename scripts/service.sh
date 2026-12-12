#!/usr/bin/env bash
# Run Job Agent as two systemd *user* services (no sudo): they start when you log in and
# restart by themselves if they crash.
#
#   scripts/service.sh install     copy the services and start them at every login
#   scripts/service.sh start|stop|restart|status
#   scripts/service.sh logs [backend|frontend]    follow the logs (Ctrl+C to quit)
#   scripts/service.sh uninstall   stop them and remove them
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
SERVICES=(job-agent-backend.service job-agent-frontend.service)

install() {
  local node_bin
  node_bin="$(dirname "$(command -v node)")" || { echo "node not found: open a terminal where 'node -v' works"; exit 1; }
  mkdir -p "$UNIT_DIR"
  for unit in "${SERVICES[@]}"; do
    sed -e "s|@APP_DIR@|$APP_DIR|g" -e "s|@NODE_BIN@|$node_bin|g" \
      "$APP_DIR/deploy/systemd/$unit" > "$UNIT_DIR/$unit"
  done
  systemctl --user daemon-reload
  systemctl --user enable --now "${SERVICES[@]}"
  echo "Installed. Dashboard: http://localhost:3000   API: http://localhost:8010"
}

uninstall() {
  systemctl --user disable --now "${SERVICES[@]}" || true
  for unit in "${SERVICES[@]}"; do rm -f "$UNIT_DIR/$unit"; done
  systemctl --user daemon-reload
  echo "Removed. You can use ./start.sh again."
}

logs() {
  case "${1:-}" in
    backend) journalctl --user -u job-agent-backend -f ;;
    frontend) journalctl --user -u job-agent-frontend -f ;;
    *) journalctl --user -u job-agent-backend -u job-agent-frontend -f ;;
  esac
}

case "${1:-}" in
  install) install ;;
  uninstall) uninstall ;;
  start | stop | restart) systemctl --user "$1" "${SERVICES[@]}" ;;
  status) systemctl --user --no-pager status "${SERVICES[@]}" ;;
  logs) logs "${2:-}" ;;
  *) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
