"""Discord AFK Voice Channel Bot.

Keeps the bot connected to a configured voice channel indefinitely,
with slash commands (/join, /leave, /status, /ping), persistent state,
and automatic reconnection on disconnects or restarts.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Union

import discord
from discord import app_commands
from discord.ext import tasks

from config import BotConfig
from state import StateStore

VoiceTarget = Union[discord.VoiceChannel, discord.StageChannel]

logger = logging.getLogger("simple-discord-AFK-bot")


def format_duration(delta_seconds: float) -> str:
    """Format a duration in seconds into a human-readable string."""
    total = max(0, int(delta_seconds))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, seconds = divmod(rem, 60)

    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours or days:
        parts.append(f"{hours}h")
    if minutes or hours or days:
        parts.append(f"{minutes}m")
    parts.append(f"{seconds}s")
    return " ".join(parts)


class AfkBot(discord.Client):
    """Discord client that maintains an indefinite AFK voice connection."""

    def __init__(self, config: BotConfig, state: StateStore) -> None:
        intents = discord.Intents.default()
        intents.voice_states = True
        super().__init__(intents=intents)

        self.config = config
        self.state = state
        self.tree = app_commands.CommandTree(self)
        self._connect_locks: dict[int, asyncio.Lock] = {}
        self._connected_since: dict[int, datetime] = {}
        self._initial_sync_done = False

        self._register_commands()

    def _get_lock(self, guild_id: int) -> asyncio.Lock:
        lock = self._connect_locks.get(guild_id)
        if lock is None:
            lock = asyncio.Lock()
            self._connect_locks[guild_id] = lock
        return lock

    def is_authorized(self, interaction: discord.Interaction) -> bool:
        """Check whether the invoking user is allowed to control the bot."""
        if self.config.allowed_user_ids:
            if interaction.user.id not in self.config.allowed_user_ids:
                return False

        if self.config.require_manage_channels:
            if isinstance(interaction.user, discord.Member):
                perms = interaction.user.guild_permissions
                if not (perms.manage_channels or perms.administrator):
                    return False
            else:
                return False

        return True

    def _register_commands(self) -> None:
        @self.tree.command(
            name="join",
            description="Join a voice channel and stay AFK indefinitely.",
        )
        @app_commands.describe(
            channel="Voice channel to join (defaults to your current voice channel)."
        )
        async def join_command(
            interaction: discord.Interaction,
            channel: VoiceTarget | None = None,
        ) -> None:
            await self.handle_join(interaction, channel)

        @self.tree.command(
            name="leave",
            description="Leave the voice channel and disable auto-rejoin for this server.",
        )
        async def leave_command(interaction: discord.Interaction) -> None:
            await self.handle_leave(interaction)

        @self.tree.command(
            name="status",
            description="Show the bot's current AFK voice connection status.",
        )
        async def status_command(interaction: discord.Interaction) -> None:
            await self.handle_status(interaction)

        @self.tree.command(
            name="ping",
            description="Check bot responsiveness and Discord gateway latency.",
        )
        async def ping_command(interaction: discord.Interaction) -> None:
            await self.handle_ping(interaction)

    async def handle_join(
        self,
        interaction: discord.Interaction,
        channel: VoiceTarget | None = None,
    ) -> None:
        if interaction.guild is None:
            await interaction.response.send_message(
                "This command can only be used inside a server.", ephemeral=True
            )
            return

        if not self.is_authorized(interaction):
            await interaction.response.send_message(
                "You do not have permission to use this command.", ephemeral=True
            )
            return

        target: VoiceTarget | None = channel
        if target is None:
            if isinstance(interaction.user, discord.Member) and interaction.user.voice:
                user_ch = interaction.user.voice.channel
                if isinstance(user_ch, (discord.VoiceChannel, discord.StageChannel)):
                    target = user_ch

        if target is None:
            await interaction.response.send_message(
                "Please specify a voice channel or join one first before running `/join`.",
                ephemeral=True,
            )
            return

        bot_member = interaction.guild.me
        if bot_member is not None:
            perms = target.permissions_for(bot_member)
            if not perms.connect:
                await interaction.response.send_message(
                    f"I don't have permission to connect to **{target.name}**.",
                    ephemeral=True,
                )
                return

        await interaction.response.defer(ephemeral=True)
        try:
            self.state.set_channel(interaction.guild.id, target.id)
            await self.ensure_voice_connected(interaction.guild, target.id)
        except Exception as exc:
            logger.exception("Failed to join voice channel %s: %s", target.id, exc)
            await interaction.followup.send(
                f"Failed to join **{target.name}**: `{exc}`", ephemeral=True
            )
            return

        await interaction.followup.send(
            f"Joined **{target.name}** (`{target.id}`). "
            f"I will stay AFK here indefinitely"
            f"{' with auto-rejoin enabled' if self.config.auto_rejoin else ''}.",
            ephemeral=True,
        )

    async def handle_leave(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            await interaction.response.send_message(
                "This command can only be used inside a server.", ephemeral=True
            )
            return

        if not self.is_authorized(interaction):
            await interaction.response.send_message(
                "You do not have permission to use this command.", ephemeral=True
            )
            return

        # Clear saved state first so watchdog/on_voice_state_update won't rejoin.
        was_saved = self.state.clear_channel(interaction.guild.id)
        self._connected_since.pop(interaction.guild.id, None)

        vc = interaction.guild.voice_client
        if vc is not None and vc.is_connected():
            await vc.disconnect(force=True)
            await interaction.response.send_message(
                "Left the voice channel and disabled auto-rejoin for this server.",
                ephemeral=True,
            )
            return

        if was_saved:
            await interaction.response.send_message(
                "Cleared saved AFK channel. (Bot was not currently connected.)",
                ephemeral=True,
            )
        else:
            await interaction.response.send_message(
                "I'm not currently in a voice channel.", ephemeral=True
            )

    async def handle_status(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            await interaction.response.send_message(
                "This command can only be used inside a server.", ephemeral=True
            )
            return

        vc = interaction.guild.voice_client
        saved_id = self.state.get_channel(interaction.guild.id)
        latency_ms = round(self.latency * 1000)

        if vc is not None and vc.is_connected() and vc.channel is not None:
            since = self._connected_since.get(interaction.guild.id)
            uptime_str = (
                format_duration((datetime.now(timezone.utc) - since).total_seconds())
                if since
                else "unknown"
            )
            conn_line = f"Connected to **{vc.channel.name}** (`{vc.channel.id}`)"
            uptime_line = f"Session uptime: `{uptime_str}`"
        else:
            conn_line = "Not connected to any voice channel"
            uptime_line = "Session uptime: `0s`"

        saved_line = f"`{saved_id}`" if saved_id is not None else "None"
        await interaction.response.send_message(
            "\n".join(
                [
                    f"**AFK Bot Status**",
                    f"- Connection: {conn_line}",
                    f"- {uptime_line}",
                    f"- Saved channel: {saved_line}",
                    f"- Auto-rejoin: `{self.config.auto_rejoin}`",
                    f"- Self-mute / Self-deaf: `{self.config.self_mute}` / `{self.config.self_deaf}`",
                    f"- Gateway latency: `{latency_ms} ms`",
                ]
            ),
            ephemeral=True,
        )

    async def handle_ping(self, interaction: discord.Interaction) -> None:
        latency_ms = round(self.latency * 1000)
        await interaction.response.send_message(
            f"Pong! Gateway latency: `{latency_ms} ms`", ephemeral=True
        )

    async def ensure_voice_connected(
        self, guild: discord.Guild, channel_id: int
    ) -> discord.VoiceClient | None:
        """Connect or move the bot to `channel_id` in `guild` safely."""
        async with self._get_lock(guild.id):
            channel = guild.get_channel(channel_id)
            if channel is None:
                try:
                    fetched = await self.fetch_channel(channel_id)
                    if isinstance(fetched, (discord.VoiceChannel, discord.StageChannel)):
                        channel = fetched
                except discord.DiscordException as exc:
                    logger.warning(
                        "Could not fetch channel %s in guild %s: %s",
                        channel_id,
                        guild.id,
                        exc,
                    )
                    return None

            if not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
                logger.warning(
                    "Channel %s in guild %s is not a voice/stage channel.",
                    channel_id,
                    guild.id,
                )
                return None

            vc = guild.voice_client
            if vc is not None and vc.is_connected():
                if vc.channel is not None and vc.channel.id == channel.id:
                    return vc
                logger.info(
                    "Moving voice client in guild %s to #%s (%s).",
                    guild.id,
                    channel.name,
                    channel.id,
                )
                await vc.move_to(channel)
                await guild.change_voice_state(
                    channel=channel,
                    self_mute=self.config.self_mute,
                    self_deaf=self.config.self_deaf,
                )
                self._connected_since.setdefault(guild.id, datetime.now(timezone.utc))
                return vc

            if vc is not None:
                # Stale disconnected VoiceClient instance
                try:
                    await vc.disconnect(force=True)
                except Exception:
                    pass

            logger.info(
                "Connecting to #%s (%s) in guild %s (self_mute=%s, self_deaf=%s).",
                channel.name,
                channel.id,
                guild.id,
                self.config.self_mute,
                self.config.self_deaf,
            )
            new_vc = await channel.connect(
                timeout=60.0,
                reconnect=True,
                self_deaf=self.config.self_deaf,
                self_mute=self.config.self_mute,
            )
            self._connected_since[guild.id] = datetime.now(timezone.utc)
            return new_vc

    async def setup_hook(self) -> None:
        if not self._initial_sync_done:
            if self.config.guild_id is not None:
                guild_obj = discord.Object(id=self.config.guild_id)
                self.tree.copy_global_to(guild=guild_obj)
                synced = await self.tree.sync(guild=guild_obj)
                logger.info(
                    "Synced %d slash command(s) to guild %s.",
                    len(synced),
                    self.config.guild_id,
                )
            else:
                synced = await self.tree.sync()
                logger.info("Synced %d global slash command(s).", len(synced))
            self._initial_sync_done = True

        if not self.watchdog_loop.is_running():
            self.watchdog_loop.start()

    async def on_ready(self) -> None:
        logger.info(
            "Logged in as %s (ID: %s) across %d guild(s).",
            self.user,
            self.user.id if self.user else "unknown",
            len(self.guilds),
        )
        await self._restore_saved_channels()

    async def _restore_saved_channels(self) -> None:
        saved = self.state.all_channels()

        if self.config.default_channel_id is not None:
            ch = self.get_channel(self.config.default_channel_id)
            if isinstance(ch, (discord.VoiceChannel, discord.StageChannel)):
                if ch.guild.id not in saved:
                    logger.info(
                        "Applying DEFAULT_CHANNEL_ID=%s for guild %s.",
                        ch.id,
                        ch.guild.id,
                    )
                    self.state.set_channel(ch.guild.id, ch.id)
                    saved[ch.guild.id] = ch.id

        for guild_id, channel_id in saved.items():
            guild = self.get_guild(guild_id)
            if guild is None:
                logger.warning("Guild %s not found; skipping restore.", guild_id)
                continue
            try:
                await self.ensure_voice_connected(guild, channel_id)
            except Exception as exc:
                logger.error(
                    "Failed to restore voice channel %s in guild %s: %s",
                    channel_id,
                    guild_id,
                    exc,
                )

    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        if self.user is None or member.id != self.user.id:
            return

        if not self.config.auto_rejoin:
            return

        target_id = self.state.get_channel(member.guild.id)
        if target_id is None:
            return

        if after.channel is None:
            logger.warning(
                "Bot disconnected from voice in guild %s; reconnecting in 5s.",
                member.guild.id,
            )
            self._connected_since.pop(member.guild.id, None)
            await asyncio.sleep(5)
            # Re-check in case /leave was called during the 5s sleep
            current_target = self.state.get_channel(member.guild.id)
            if current_target is not None:
                try:
                    await self.ensure_voice_connected(member.guild, current_target)
                except Exception as exc:
                    logger.error(
                        "Reconnect failed in guild %s: %s", member.guild.id, exc
                    )
        elif after.channel.id != target_id:
            logger.info(
                "Bot was moved to %s (%s) in guild %s; returning to target %s in 3s.",
                after.channel.name,
                after.channel.id,
                member.guild.id,
                target_id,
            )
            await asyncio.sleep(3)
            current_target = self.state.get_channel(member.guild.id)
            if current_target is not None:
                try:
                    await self.ensure_voice_connected(member.guild, current_target)
                except Exception as exc:
                    logger.error(
                        "Failed to move back to %s in guild %s: %s",
                        current_target,
                        member.guild.id,
                        exc,
                    )

    @tasks.loop(seconds=30)
    async def watchdog_loop(self) -> None:
        """Periodically verify voice connections and reconnect if dropped."""
        if not self.config.auto_rejoin:
            return

        for guild_id, channel_id in self.state.all_channels().items():
            guild = self.get_guild(guild_id)
            if guild is None:
                continue
            vc = guild.voice_client
            if vc is None or not vc.is_connected():
                logger.info(
                    "Watchdog detected disconnected state in guild %s; reconnecting to %s.",
                    guild_id,
                    channel_id,
                )
                try:
                    await self.ensure_voice_connected(guild, channel_id)
                except Exception as exc:
                    logger.error(
                        "Watchdog reconnect failed for guild %s: %s", guild_id, exc
                    )

    @watchdog_loop.before_loop
    async def before_watchdog(self) -> None:
        await self.wait_until_ready()


def configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def main() -> None:
    config = BotConfig.from_env()
    configure_logging(config.log_level)
    state = StateStore(config.state_file)
    bot = AfkBot(config=config, state=state)
    bot.run(config.token, log_handler=None)


if __name__ == "__main__":
    main()
