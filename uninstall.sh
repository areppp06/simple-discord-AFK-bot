#!/usr/bin/env bash
set -euo pipefail

SERVICE_NAME="simple-discord-AFK-bot"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"

if [[ $EUID -eq 0 ]]; then
  SUDO=""
else
  SUDO="sudo"
fi

if systemctl list-unit-files | grep -q "^${SERVICE_NAME}.service"; then
  echo "Stopping and disabling ${SERVICE_NAME}..."
  ${SUDO} systemctl disable --now "${SERVICE_NAME}" || true
  ${SUDO} rm -f "${SERVICE_FILE}"
  ${SUDO} systemctl daemon-reload
  echo "Removed ${SERVICE_FILE}."
else
  echo "Service ${SERVICE_NAME} is not installed."
fi
