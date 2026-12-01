#!/usr/bin/env bash
set -euo pipefail

SERVICE_NAME="simple-discord-AFK-bot"
INSTALL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${INSTALL_DIR}/.env"
VENV_DIR="${INSTALL_DIR}/.venv"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"

if [[ $EUID -eq 0 ]]; then
  SUDO=""
  RUN_USER="${SUDO_USER:-root}"
else
  SUDO="sudo"
  RUN_USER="$(whoami)"
fi

echo "=========================================="
echo "  ${SERVICE_NAME} - Quick Installer"
echo "=========================================="
echo "Install directory : ${INSTALL_DIR}"
echo "Service user      : ${RUN_USER}"
echo ""

# 1. Check systemd
if ! command -v systemctl >/dev/null 2>&1; then
  echo "Error: systemctl not found. This installer requires a Linux system with systemd."
  exit 1
fi

# 2. Install system prerequisites if missing
install_prereqs() {
  if command -v apt-get >/dev/null 2>&1; then
    echo "Installing prerequisites via apt-get..."
    ${SUDO} apt-get update -qq
    ${SUDO} apt-get install -y -qq python3 python3-venv python3-pip libopus0
  elif command -v dnf >/dev/null 2>&1; then
    echo "Installing prerequisites via dnf..."
    ${SUDO} dnf install -y -q python3 python3-pip opus
  elif command -v pacman >/dev/null 2>&1; then
    echo "Installing prerequisites via pacman..."
    ${SUDO} pacman -Sy --noconfirm --needed python python-pip opus
  else
    echo "Warning: Unsupported package manager. Ensure python3, python3-venv, and opus are installed."
  fi
}

if ! command -v python3 >/dev/null 2>&1 || ! python3 -m venv --help >/dev/null 2>&1; then
  install_prereqs
fi

# 3. Create virtual environment and install dependencies
echo "Setting up Python virtual environment..."
python3 -m venv "${VENV_DIR}"
"${VENV_DIR}/bin/pip" install --upgrade pip -q
"${VENV_DIR}/bin/pip" install -r "${INSTALL_DIR}/requirements.txt" -q

# 4. Interactive .env configuration
prompt_bool() {
  local prompt_text="$1"
  local default_val="$2"
  local reply
  while true; do
    read -rp "${prompt_text} [${default_val}]: " reply
    reply="${reply:-$default_val}"
    case "${reply,,}" in
      y|yes|true|1) echo "true"; return 0 ;;
      n|no|false|0) echo "false"; return 0 ;;
      *) echo "Please answer y or n." ;;
    esac
  done
}

prompt_optional_id() {
  local prompt_text="$1"
  local reply
  while true; do
    read -rp "${prompt_text} (optional, press Enter to skip): " reply
    reply="${reply//[[:space:]]/}"
    if [[ -z "${reply}" || "${reply}" =~ ^[0-9]+$ ]]; then
      echo "${reply}"
      return 0
    fi
    echo "Invalid ID: must be digits only (or empty to skip)."
  done
}

configure_env() {
  echo ""
  echo "--- Bot Configuration (.env) ---"
  local token=""
  while [[ -z "${token}" ]]; do
    read -rsp "Enter DISCORD_TOKEN (input hidden): " token
    echo ""
    token="${token//[[:space:]]/}"
    if [[ -z "${token}" ]]; then
      echo "DISCORD_TOKEN cannot be empty."
    fi
  done

  local guild_id
  guild_id="$(prompt_optional_id "Enter GUILD_ID for instant slash command sync")"

  local default_channel_id
  default_channel_id="$(prompt_optional_id "Enter DEFAULT_CHANNEL_ID to auto-join on first boot")"

  local self_deaf
  self_deaf="$(prompt_bool "Self-deafen bot in voice channel? (y/n)" "y")"

  local self_mute
  self_mute="$(prompt_bool "Self-mute bot in voice channel? (y/n)" "y")"

  local auto_rejoin
  auto_rejoin="$(prompt_bool "Auto-rejoin if disconnected or restarted? (y/n)" "y")"

  local require_manage
  require_manage="$(prompt_bool "Restrict /join and /leave to Manage Channels permission? (y/n)" "n")"

  cat > "${ENV_FILE}" <<EOF
DISCORD_TOKEN=${token}
GUILD_ID=${guild_id}
DEFAULT_CHANNEL_ID=${default_channel_id}
SELF_DEAF=${self_deaf}
SELF_MUTE=${self_mute}
AUTO_REJOIN=${auto_rejoin}
ALLOWED_USER_IDS=
REQUIRE_MANAGE_CHANNELS=${require_manage}
LOG_LEVEL=INFO
EOF

  chmod 600 "${ENV_FILE}"
  if [[ $EUID -eq 0 && "${RUN_USER}" != "root" ]]; then
    chown "${RUN_USER}:${RUN_USER}" "${ENV_FILE}"
  fi
  echo "Saved configuration to ${ENV_FILE} (mode 600)."
}

if [[ -f "${ENV_FILE}" ]]; then
  echo ""
  read -rp "Existing .env found at ${ENV_FILE}. Reconfigure it? [y/N]: " reconf
  if [[ "${reconf,,}" == "y" || "${reconf,,}" == "yes" ]]; then
    configure_env
  else
    echo "Keeping existing .env."
  fi
else
  configure_env
fi

if [[ $EUID -eq 0 && "${RUN_USER}" != "root" ]]; then
  chown -R "${RUN_USER}:${RUN_USER}" "${VENV_DIR}"
fi

# 5. Create and enable systemd service
echo ""
echo "Installing systemd service at ${SERVICE_FILE}..."
${SUDO} tee "${SERVICE_FILE}" >/dev/null <<EOF
[Unit]
Description=Simple Discord AFK Voice Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${RUN_USER}
WorkingDirectory=${INSTALL_DIR}
ExecStart=${VENV_DIR}/bin/python ${INSTALL_DIR}/bot.py
Restart=always
RestartSec=10
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF

${SUDO} systemctl daemon-reload
${SUDO} systemctl enable --now "${SERVICE_NAME}"

echo ""
echo "=========================================="
echo "  Installation complete!"
echo "=========================================="
echo "Check status : ${SUDO} systemctl status ${SERVICE_NAME}"
echo "View logs    : ${SUDO} journalctl -u ${SERVICE_NAME} -f"
echo "Restart bot  : ${SUDO} systemctl restart ${SERVICE_NAME}"
echo "Stop bot     : ${SUDO} systemctl stop ${SERVICE_NAME}"
