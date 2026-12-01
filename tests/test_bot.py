"""Unit tests for config, state store, and AFK bot handlers."""

from __future__ import annotations

import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

# Provide lightweight discord stubs if discord.py is not installed in the test env.
if "discord" not in sys.modules:
    discord_mod = types.ModuleType("discord")

    class _Intents:
        def __init__(self) -> None:
            self.voice_states = False

        @classmethod
        def default(cls) -> _Intents:
            return cls()

    class _Client:
        def __init__(self, *, intents=None) -> None:
            self.intents = intents
            self.user = MagicMock(id=999)
            self.latency = 0.042
            self.guilds = []

        def get_guild(self, guild_id: int):
            return None

        def get_channel(self, channel_id: int):
            return None

        async def wait_until_ready(self) -> None:
            return None

    class _VoiceChannel:
        id: int
        name: str

        def permissions_for(self, member):
            pass

        async def connect(self, **kwargs):
            pass

    class _StageChannel:
        pass

    class _Member:
        pass

    class _Object:
        def __init__(self, id: int) -> None:
            self.id = id

    class _DiscordException(Exception):
        pass

    app_commands_mod = types.ModuleType("discord.app_commands")

    class _CommandTree:
        def __init__(self, client) -> None:
            self.client = client

        def command(self, **kwargs):
            def decorator(fn):
                return fn
            return decorator

        def copy_global_to(self, *, guild) -> None:
            pass

        async def sync(self, *, guild=None):
            return []

    def _describe(**kwargs):
        def decorator(fn):
            return fn
        return decorator

    app_commands_mod.CommandTree = _CommandTree
    app_commands_mod.describe = _describe

    ext_mod = types.ModuleType("discord.ext")
    tasks_mod = types.ModuleType("discord.ext.tasks")

    class _Loop:
        def __init__(self, coro) -> None:
            self.coro = coro
            self._running = False

        def start(self) -> None:
            self._running = True

        def is_running(self) -> bool:
            return self._running

        def before_loop(self, fn):
            return fn

    def _loop(**kwargs):
        def decorator(fn):
            return _Loop(fn)
        return decorator

    tasks_mod.loop = _loop
    ext_mod.tasks = tasks_mod

    discord_mod.Intents = _Intents
    discord_mod.Client = _Client
    discord_mod.VoiceChannel = _VoiceChannel
    discord_mod.StageChannel = _StageChannel
    discord_mod.Member = _Member
    discord_mod.Object = _Object
    discord_mod.DiscordException = _DiscordException
    discord_mod.app_commands = app_commands_mod
    discord_mod.ext = ext_mod

    sys.modules["discord"] = discord_mod
    sys.modules["discord.app_commands"] = app_commands_mod
    sys.modules["discord.ext"] = ext_mod
    sys.modules["discord.ext.tasks"] = tasks_mod

import discord  # noqa: E402
from bot import AfkBot, format_duration  # noqa: E402
from config import BotConfig  # noqa: E402
from state import StateStore  # noqa: E402


class TestConfig(unittest.TestCase):
    def test_from_env_valid(self) -> None:
        env = {
            "DISCORD_TOKEN": "test-token-123",
            "GUILD_ID": "111222333",
            "DEFAULT_CHANNEL_ID": "444555666",
            "SELF_DEAF": "false",
            "SELF_MUTE": "true",
            "AUTO_REJOIN": "true",
            "ALLOWED_USER_IDS": "10, 20",
            "REQUIRE_MANAGE_CHANNELS": "true",
            "LOG_LEVEL": "debug",
        }
        with patch.dict(os.environ, env, clear=True):
            cfg = BotConfig.from_env()
        self.assertEqual(cfg.token, "test-token-123")
        self.assertEqual(cfg.guild_id, 111222333)
        self.assertEqual(cfg.default_channel_id, 444555666)
        self.assertFalse(cfg.self_deaf)
        self.assertTrue(cfg.self_mute)
        self.assertEqual(cfg.allowed_user_ids, frozenset({10, 20}))
        self.assertTrue(cfg.require_manage_channels)
        self.assertEqual(cfg.log_level, "DEBUG")

    def test_from_env_missing_token_raises(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                BotConfig.from_env()


class TestStateStore(unittest.TestCase):
    def test_save_load_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "data" / "state.json"
            store = StateStore(path)
            self.assertEqual(store.all_channels(), {})

            store.set_channel(1001, 2002)
            self.assertEqual(store.get_channel(1001), 2002)

            reloaded = StateStore(path)
            self.assertEqual(reloaded.get_channel(1001), 2002)

            self.assertTrue(reloaded.clear_channel(1001))
            self.assertFalse(reloaded.clear_channel(1001))
            self.assertIsNone(StateStore(path).get_channel(1001))

    def test_corrupt_json_falls_back_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "state.json"
            path.write_text("{not valid json", encoding="utf-8")
            store = StateStore(path)
            self.assertEqual(store.all_channels(), {})


class TestAfkBot(unittest.IsolatedAsyncioTestCase):
    def _make_bot(self, tmpdir: str) -> AfkBot:
        cfg = BotConfig(
            token="test-token",
            guild_id=None,
            default_channel_id=None,
            self_deaf=True,
            self_mute=True,
            auto_rejoin=True,
            allowed_user_ids=frozenset(),
            require_manage_channels=False,
            log_level="INFO",
            state_file=Path(tmpdir) / "state.json",
        )
        return AfkBot(cfg, StateStore(cfg.state_file))

    async def test_join_and_leave_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bot = self._make_bot(tmpdir)

            vc_mock = MagicMock()
            vc_mock.is_connected.return_value = True
            vc_mock.disconnect = AsyncMock()

            channel = MagicMock(spec=discord.VoiceChannel)
            channel.id = 555
            channel.name = "AFK Lounge"
            channel.permissions_for.return_value = MagicMock(connect=True)
            channel.connect = AsyncMock(return_value=vc_mock)

            guild = MagicMock()
            guild.id = 123
            guild.me = MagicMock()
            guild.voice_client = None
            guild.get_channel.return_value = channel

            interaction = MagicMock()
            interaction.guild = guild
            interaction.user = MagicMock(id=42)
            interaction.response = MagicMock()
            interaction.response.defer = AsyncMock()
            interaction.response.send_message = AsyncMock()
            interaction.followup = MagicMock()
            interaction.followup.send = AsyncMock()

            await bot.handle_join(interaction, channel)

            self.assertEqual(bot.state.get_channel(123), 555)
            channel.connect.assert_awaited_once()
            interaction.followup.send.assert_awaited_once()

            guild.voice_client = vc_mock
            await bot.handle_leave(interaction)
            self.assertIsNone(bot.state.get_channel(123))
            vc_mock.disconnect.assert_awaited_once_with(force=True)

    def test_format_duration(self) -> None:
        self.assertEqual(format_duration(5), "5s")
        self.assertEqual(format_duration(3661), "1h 1m 1s")
        self.assertEqual(format_duration(90061), "1d 1h 1m 1s")


if __name__ == "__main__":
    unittest.main()
