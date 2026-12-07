import aiohttp
import discord
from discord.ext import commands
from config import (
    AGENDA_CHANNEL_ID,
    DISCORD_TOKEN,
    F1_NOTIFICATIONS_CHANNEL_ID,
    GUILD_ID,
    LOG_CHANNEL_ID,
    NOTES_CHANNEL_ID,
    WELCOME_CHANNEL_ID,
)
from database import init_db

EXTENSIONS = ("cogs.f1", "cogs.notes", "cogs.agenda", "cogs.general")


class ServerBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        super().__init__(command_prefix="!", intents=intents)
        self.http_session: aiohttp.ClientSession | None = None

    async def get_http_session(self) -> aiohttp.ClientSession:
        if self.http_session is None or self.http_session.closed:
            self.http_session = aiohttp.ClientSession()
        return self.http_session

    async def setup_hook(self) -> None:
        await self.get_http_session()
        await init_db()

        for ext in EXTENSIONS:
            await self.load_extension(ext)

        if GUILD_ID:
            guild = discord.Object(id=GUILD_ID)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()
        print("Slash commands synced")

    async def close(self) -> None:
        if self.http_session and not self.http_session.closed:
            await self.http_session.close()
        await super().close()


bot = ServerBot()


@bot.event
async def on_ready() -> None:
    print(f"Logged in as {bot.user} ({len(bot.guilds)} guild(s))")
    print(f"Welcome channel: {'enabled' if WELCOME_CHANNEL_ID else 'disabled'}")
    print(f"Log channel: {'enabled' if LOG_CHANNEL_ID else 'disabled'}")
    print(f"F1 alerts channel: {'enabled' if F1_NOTIFICATIONS_CHANNEL_ID else 'disabled'}")
    print(f"Notes channel: {'enabled' if NOTES_CHANNEL_ID else 'disabled'}")
    print(f"Agenda channel: {'enabled' if AGENDA_CHANNEL_ID else 'disabled'}")


if __name__ == "__main__":
    if not DISCORD_TOKEN:
        raise RuntimeError("DISCORD_TOKEN is not set in environment variables.")
    bot.run(DISCORD_TOKEN)
