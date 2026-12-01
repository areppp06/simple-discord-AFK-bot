"""Configuration loader for the Discord AFK Voice Bot."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - fallback when dotenv isn't installed
    load_dotenv = None


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _parse_optional_int(value: str | None, name: str) -> int | None:
    if value is None or value.strip() == "":
        return None
    try:
        return int(value.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid integer for {name}: {value!r}") from exc


def _parse_int_set(value: str | None) -> frozenset[int]:
    if not value or not value.strip():
        return frozenset()
    result: set[int] = set()
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            result.add(int(part))
        except ValueError as exc:
            raise ValueError(f"Invalid user ID in ALLOWED_USER_IDS: {part!r}") from exc
    return frozenset(result)


@dataclass(frozen=True)
class BotConfig:
    """Validated runtime configuration loaded from environment variables."""

    token: str
    guild_id: int | None
    default_channel_id: int | None
    self_deaf: bool
    self_mute: bool
    auto_rejoin: bool
    allowed_user_ids: frozenset[int]
    require_manage_channels: bool
    log_level: str
    state_file: Path

    @classmethod
    def from_env(cls, env_path: Path | None = None) -> BotConfig:
        """Load configuration from `.env` (if present) and process environment."""
        if load_dotenv is not None:
            load_dotenv(dotenv_path=env_path, override=False)

        token = os.getenv("DISCORD_TOKEN", "").strip()
        if not token or token == "your_discord_bot_token_here":
            raise ValueError(
                "DISCORD_TOKEN is missing or not configured. "
                "Set it in .env or environment variables."
            )

        state_path = Path(os.getenv("STATE_FILE", "data/state.json"))

        return cls(
            token=token,
            guild_id=_parse_optional_int(os.getenv("GUILD_ID"), "GUILD_ID"),
            default_channel_id=_parse_optional_int(
                os.getenv("DEFAULT_CHANNEL_ID"), "DEFAULT_CHANNEL_ID"
            ),
            self_deaf=_parse_bool(os.getenv("SELF_DEAF"), True),
            self_mute=_parse_bool(os.getenv("SELF_MUTE"), True),
            auto_rejoin=_parse_bool(os.getenv("AUTO_REJOIN"), True),
            allowed_user_ids=_parse_int_set(os.getenv("ALLOWED_USER_IDS")),
            require_manage_channels=_parse_bool(
                os.getenv("REQUIRE_MANAGE_CHANNELS"), False
            ),
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
            state_file=state_path,
        )
