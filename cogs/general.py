import asyncio
from datetime import datetime, timezone
import discord
from discord import app_commands
from discord.ext import commands
from config import LOG_CHANNEL_ID, WELCOME_CHANNEL_ID
from utils import schedule_auto_delete


class GeneralCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="help", description="Show all available bot commands")
    async def help_cmd(self, interaction: discord.Interaction) -> None:
        embed = discord.Embed(
            title="📖 Command Reference",
            description="───────────────────────",
            color=discord.Color.from_rgb(88, 101, 242),
            timestamp=datetime.now(timezone.utc),
        )

        embed.add_field(
            name="🏎️ Formula 1",
            value=(
                "`/f1` — Next Grand Prix\n"
                "`/f1_calendar` — Full season calendar\n"
                "`/f1_next_session` — Next upcoming session\n"
                "`/f1_result` — Latest race result\n"
                "`/f1_drivers` — Drivers standings\n"
                "`/f1_constructors` — Constructors standings\n"
                "`/f1_weather` — Circuit weather\n"
                "🚨 *Yellow/Red flags, SC & VSC alerts posted automatically in real time*"
            ),
            inline=False,
        )

        embed.add_field(
            name="📒 Notes",
            value=(
                "`/note_new` — Create note via modal form\n"
                "`/note_add` — Add note inline\n"
                "`/note_add_file` — Add note with attachment\n"
                "`/notes` — List all notes\n"
                "`/notes_category` — Filter by category\n"
                "`/note` — View note by ID\n"
                "`/note_delete` · `/note_edit` · `/note_pin` · `/note_search`"
            ),
            inline=False,
        )

        embed.add_field(
            name="📅 Agenda",
            value=(
                "`/agenda_add` — New event via modal form\n"
                "`/agenda` — Upcoming events\n"
                "`/agenda_today` — Today's events\n"
                "`/agenda_week` — Weekly schedule\n"
                "`/agenda_view` — Event details\n"
                "`/agenda_delete` · `/agenda_complete`"
            ),
            inline=False,
        )

        embed.add_field(name="⚙️ General", value="`/help` — Show this menu", inline=False)
        embed.set_footer(text="⏳ Responses auto-delete after 5 minutes")

        await interaction.response.send_message(embed=embed)
        msg = await interaction.original_response()
        schedule_auto_delete(msg)

    async def _send_welcome(self, member: discord.Member) -> None:
        if not WELCOME_CHANNEL_ID:
            return
        try:
            channel = self.bot.get_channel(int(WELCOME_CHANNEL_ID))
            if not channel:
                return
            embed = discord.Embed(
                title="👋 Welcome!",
                description=(
                    f"───────────────────────\n"
                    f"Hello {member.mention}, welcome to **{member.guild.name}**! 🎉\n"
                    f"───────────────────────"
                ),
                color=discord.Color.from_rgb(46, 204, 113),
                timestamp=datetime.now(timezone.utc),
            )
            embed.set_thumbnail(url=member.display_avatar.url)
            embed.add_field(name="👤 Member", value=member.name, inline=True)
            embed.add_field(name="🔢 Member #", value=f"#{member.guild.member_count}", inline=True)
            embed.add_field(
                name="📅 Account Created",
                value=member.created_at.strftime("%d/%m/%Y"),
                inline=True,
            )
            embed.set_footer(text=f"ID: {member.id}")
            await channel.send(embed=embed)
        except Exception as exc:
            print(f"[Events] Failed to send welcome message: {exc}")

    async def _log_member_join(self, member: discord.Member) -> None:
        if not LOG_CHANNEL_ID:
            return
        try:
            log_channel = self.bot.get_channel(int(LOG_CHANNEL_ID))
            if not log_channel:
                return
            embed = discord.Embed(
                title="📥 Member Joined",
                description=f"**{member.name}** ({member.mention})",
                color=discord.Color.green(),
                timestamp=datetime.now(timezone.utc),
            )
            embed.set_thumbnail(url=member.display_avatar.url)
            embed.add_field(
                name="📅 Account Created",
                value=member.created_at.strftime("%d/%m/%Y %H:%M"),
                inline=True,
            )
            embed.add_field(
                name="🔢 Total Members", value=str(member.guild.member_count), inline=True
            )
            embed.set_footer(text=f"ID: {member.id}")
            await log_channel.send(embed=embed)
        except Exception as exc:
            print(f"[Events] Failed to log member join: {exc}")

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        await asyncio.gather(self._send_welcome(member), self._log_member_join(member))

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        if not LOG_CHANNEL_ID:
            return
        try:
            log_channel = self.bot.get_channel(int(LOG_CHANNEL_ID))
            if not log_channel:
                return

            if member.joined_at:
                days = (datetime.now(timezone.utc) - member.joined_at).days
                if days > 365:
                    duration_str = f"{days // 365} year(s) and {days % 365} day(s)"
                elif days > 30:
                    duration_str = f"{days // 30} month(s) and {days % 30} day(s)"
                else:
                    duration_str = f"{days} day(s)"
            else:
                duration_str = "Unknown"

            embed = discord.Embed(
                title="📤 Member Left",
                description=f"**{member.name}** ({member.mention})",
                color=discord.Color.from_rgb(231, 76, 60),
                timestamp=datetime.now(timezone.utc),
            )
            embed.set_thumbnail(url=member.display_avatar.url)
            embed.add_field(name="⏱️ Time in Server", value=duration_str, inline=True)
            embed.add_field(
                name="🔢 Total Members", value=str(member.guild.member_count), inline=True
            )

            roles = [r.mention for r in member.roles if r.name != "@everyone"]
            if roles:
                embed.add_field(name="🏷️ Roles", value=" ".join(roles[:10]), inline=False)

            embed.set_footer(text=f"ID: {member.id}")
            await log_channel.send(embed=embed)
        except Exception as exc:
            print(f"[Events] Failed to log member leave: {exc}")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(GeneralCog(bot))
