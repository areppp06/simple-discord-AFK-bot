# simple-discord-AFK-bot

A lightweight Discord bot that stays AFK in a voice channel indefinitely, controlled via Discord slash commands (`/join`, `/leave`, `/status`, `/ping`), with persistent channel state and one-command `systemd` server deployment.

## Features

- **Indefinite Voice AFK**: Joins a voice or stage channel with `self_deaf` and `self_mute` enabled by default.
- **Slash Commands**:
  - `/join [channel]` — Joins the specified voice channel (or your current voice channel if omitted) and saves it for auto-rejoin.
  - `/leave` — Leaves the voice channel and clears auto-rejoin for the server.
  - `/status` — Displays connection state, session uptime, saved channel, and gateway latency.
  - `/ping` — Checks bot responsiveness.
- **Auto-Reconnect & Persistence**: Saves the active channel in `data/state.json`, automatically reconnects if disconnected or moved, and rejoins after server/bot restarts.
- **Quick Server Deployment**: Interactive `install.sh` prompts for `.env` values (`DISCORD_TOKEN`, `GUILD_ID`, etc.), sets up a Python virtualenv, and installs a `systemd` service.

## Discord Bot Setup

1. Go to the [Discord Developer Portal](https://discord.com/developers/applications) and create a **New Application**.
2. Open the **Bot** tab, click **Reset Token**, and copy your bot token.
3. Under **OAuth2 -> URL Generator**:
   - Scopes: `bot`, `applications.commands`
   - Bot Permissions: `View Channels`, `Connect`
4. Open the generated URL to invite the bot to your server.

## Quick Server Installation (Linux + systemd)

```bash
git clone https://github.com/areppp06/simple-discord-AFK-bot.git
cd simple-discord-AFK-bot
chmod +x install.sh uninstall.sh
./install.sh
```

The installer will:
1. Install `python3`, `python3-venv`, and `libopus0` (if needed).
2. Create `.venv` and install `requirements.txt`.
3. Prompt you for `DISCORD_TOKEN`, optional `GUILD_ID`, optional `DEFAULT_CHANNEL_ID`, and voice/rejoin preferences, saving them to `.env` (`chmod 600`).
4. Create, enable, and start `simple-discord-AFK-bot.service` in `systemd`.

### Useful systemd Commands

```bash
sudo systemctl status simple-discord-AFK-bot
sudo journalctl -u simple-discord-AFK-bot -f
sudo systemctl restart simple-discord-AFK-bot
sudo systemctl stop simple-discord-AFK-bot
```

To remove the systemd service:

```bash
./uninstall.sh
```

## Manual / Local Run

```bash
cp .env.example .env
# Edit .env and set DISCORD_TOKEN
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python bot.py
```
