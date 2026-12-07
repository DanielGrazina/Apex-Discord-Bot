import asyncio
import discord
from config import AUTO_DELETE_SECONDS, OWNER_ROLE_NAME


def has_owner_role(interaction: discord.Interaction) -> bool:
    if not interaction.guild:
        return False
    return any(role.name == OWNER_ROLE_NAME for role in interaction.user.roles)


async def auto_delete(msg: discord.Message, delay: int = AUTO_DELETE_SECONDS) -> None:
    await asyncio.sleep(delay)
    try:
        await msg.delete()
    except (discord.NotFound, discord.Forbidden):
        pass


def schedule_auto_delete(msg: discord.Message, delay: int = AUTO_DELETE_SECONDS) -> None:
    asyncio.create_task(auto_delete(msg, delay))


def format_countdown(dt) -> str:
    from datetime import datetime, timezone

    diff = dt - datetime.now(timezone.utc)
    if diff.total_seconds() <= 0:
        return "🔴 Already started"

    days = diff.days
    hours, remainder = divmod(diff.seconds, 3600)
    minutes = remainder // 60
    parts = []
    if days > 0:
        parts.append(f"{days}d")
    if hours > 0:
        parts.append(f"{hours}h")
    parts.append(f"{minutes}m")
    return " ".join(parts)
