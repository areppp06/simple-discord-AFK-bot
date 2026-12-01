"""Persistent JSON state store for active AFK voice channels."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)


class StateStore:
    """Stores target voice channel IDs per guild so the bot survives restarts."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._channels: dict[int, int] = {}
        self.load()

    def load(self) -> None:
        """Load persisted guild -> channel mappings from disk."""
        if not self.path.exists():
            self._channels = {}
            return

        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed to read state file %s (%s); starting fresh.", self.path, exc)
            self._channels = {}
            return

        if not isinstance(raw, dict):
            logger.warning("Unexpected state format in %s; starting fresh.", self.path)
            self._channels = {}
            return

        parsed: dict[int, int] = {}
        for guild_key, channel_val in raw.items():
            try:
                parsed[int(guild_key)] = int(channel_val)
            except (TypeError, ValueError):
                continue
        self._channels = parsed

    def save(self) -> None:
        """Atomically persist guild -> channel mappings to disk."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {str(gid): cid for gid, cid in self._channels.items()}
        tmp_path = self.path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp_path, self.path)

    def get_channel(self, guild_id: int) -> int | None:
        return self._channels.get(guild_id)

    def set_channel(self, guild_id: int, channel_id: int) -> None:
        self._channels[guild_id] = channel_id
        self.save()

    def clear_channel(self, guild_id: int) -> bool:
        if guild_id in self._channels:
            del self._channels[guild_id]
            self.save()
            return True
        return False

    def all_channels(self) -> dict[int, int]:
        return dict(self._channels)
