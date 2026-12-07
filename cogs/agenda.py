import re
from datetime import datetime, timedelta, timezone
import discord
from discord import app_commands
from discord.ext import commands, tasks
import database as db
from config import AGENDA_CHANNEL_ID, AUTO_DELETE_SECONDS, OWNER_ROLE_NAME
from utils import has_owner_role, schedule_auto_delete

REMINDER_LABELS = {
    10: "10 minutes",
    30: "30 minutes",
    60: "1 hour",
    120: "2 hours",
    1440: "1 day",
}


def parse_event_date(date_str: str) -> str | None:
    match = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})\s+(\d{1,2}):(\d{2})", date_str.strip())
    if not match:
        return None
    day, month, year, hour, minute = match.groups()
    try:
        dt = datetime(int(year), int(month), int(day), int(hour), int(minute))
        return dt.strftime("%Y-%m-%dT%H:%M")
    except ValueError:
        return None


def format_event_date(iso_str: str) -> str:
    try:
        dt = datetime.strptime(iso_str, "%Y-%m-%dT%H:%M")
        return dt.strftime("%A, %d/%m/%Y at %H:%M")
    except ValueError:
        return iso_str


def create_event_embed(event: dict, detailed: bool = False) -> discord.Embed:
    try:
        event_dt = datetime.strptime(event["event_date"], "%Y-%m-%dT%H:%M")
    except (ValueError, KeyError):
        event_dt = None

    now = datetime.now()
    is_past = event_dt and event_dt < now
    is_today = event_dt and event_dt.date() == now.date()

    if event["completed"]:
        color = discord.Color.from_rgb(149, 165, 166)
        status = "✅ Completed"
    elif is_past:
        color = discord.Color.from_rgb(231, 76, 60)
        status = "⏰ Expired"
    elif is_today:
        color = discord.Color.from_rgb(243, 156, 18)
        status = "📍 Today"
    else:
        color = discord.Color.from_rgb(46, 204, 113)
        status = "📅 Scheduled"

    embed = discord.Embed(title=f"📅 #{event['id']} — {event['title']}", color=color)

    if event.get("description"):
        desc = event["description"]
        if not detailed and len(desc) > 200:
            desc = desc[:200] + "..."
        embed.description = desc

    embed.add_field(name="📌 Status", value=status, inline=True)
    embed.add_field(name="📆 Date", value=format_event_date(event["event_date"]), inline=True)

    if event_dt and not event["completed"] and not is_past:
        diff = event_dt - now
        hours, rem = divmod(diff.seconds, 3600)
        mins = rem // 60
        parts = []
        if diff.days > 0:
            parts.append(f"{diff.days}d")
        if hours > 0:
            parts.append(f"{hours}h")
        parts.append(f"{mins}m")
        embed.add_field(name="⏳ In", value=" ".join(parts), inline=True)

    reminder_label = REMINDER_LABELS.get(
        event["reminder_minutes"], f"{event['reminder_minutes']} min"
    )
    embed.add_field(name="🔔 Reminder", value=reminder_label, inline=True)
    embed.add_field(name="👤 Author", value=event["author_name"], inline=True)
    embed.set_footer(text=f"ID: {event['id']} · Created: {event['created_at']}")
    embed.timestamp = datetime.now(timezone.utc)
    return embed


def create_agenda_list_embed(
    events: list[dict], page: int, total: int, per_page: int = 10
) -> discord.Embed:
    total_pages = max(1, (total + per_page - 1) // per_page)
    embed = discord.Embed(
        title="📅 Agenda",
        description=(
            f"───────────────────────\n"
            f"**{total}** upcoming event(s) · Page **{page + 1}**/{total_pages}\n"
            f"───────────────────────"
        ),
        color=discord.Color.from_rgb(52, 152, 219),
        timestamp=datetime.now(timezone.utc),
    )

    if not events:
        embed.add_field(name="📭 Empty", value="No upcoming events.", inline=False)
    else:
        today = datetime.now().date()
        for ev in events:
            try:
                ev_dt = datetime.strptime(ev["event_date"], "%Y-%m-%dT%H:%M")
                marker = "📍" if ev_dt.date() == today else "📅"
            except ValueError:
                marker = "📅"
            desc = ev.get("description") or ""
            if len(desc) > 60:
                desc = desc[:60] + "..."
            desc_line = f"\n{desc}" if desc else ""
            embed.add_field(
                name=f"{marker} #{ev['id']} — {ev['title']}",
                value=f"📆 {format_event_date(ev['event_date'])}{desc_line}",
                inline=False,
            )

    embed.set_footer(text="Use /agenda_view [id] to inspect an event")
    return embed


class AgendaModal(discord.ui.Modal, title="📅 New Event"):
    title_input = discord.ui.TextInput(
        label="Title",
        placeholder="e.g., Team meeting",
        required=True,
        max_length=100,
    )
    description_input = discord.ui.TextInput(
        label="Description (optional)",
        style=discord.TextStyle.paragraph,
        placeholder="Event details...",
        required=False,
        max_length=2000,
    )
    date_input = discord.ui.TextInput(
        label="Date & Time (DD/MM/YYYY HH:MM)",
        placeholder="e.g., 15/05/2026 14:30",
        required=True,
        max_length=20,
    )
    reminder_input = discord.ui.TextInput(
        label="Reminder (minutes before: 10/30/60/120/1440)",
        placeholder="30",
        required=False,
        default="30",
        max_length=5,
    )

    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot

    async def on_submit(self, interaction: discord.Interaction) -> None:
        date_iso = parse_event_date(self.date_input.value)
        if not date_iso:
            await interaction.response.send_message(
                "❌ Invalid date format. Use **DD/MM/YYYY HH:MM** (e.g. 15/05/2026 14:30).",
                ephemeral=True,
            )
            return

        try:
            event_dt = datetime.strptime(date_iso, "%Y-%m-%dT%H:%M")
            if event_dt < datetime.now():
                await interaction.response.send_message(
                    "❌ The event date must be in the future.", ephemeral=True
                )
                return
        except ValueError:
            await interaction.response.send_message("❌ Invalid date.", ephemeral=True)
            return

        try:
            reminder = int(self.reminder_input.value or "30")
            if reminder not in REMINDER_LABELS:
                reminder = 30
        except ValueError:
            reminder = 30

        await interaction.response.defer(ephemeral=True)
        event_id = await db.add_event(
            title=self.title_input.value,
            description=self.description_input.value or None,
            author_id=interaction.user.id,
            author_name=interaction.user.display_name,
            event_date=date_iso,
            reminder_minutes=reminder,
        )

        event = await db.get_event(event_id)
        if event and AGENDA_CHANNEL_ID:
            try:
                channel = self.bot.get_channel(int(AGENDA_CHANNEL_ID))
                if channel:
                    await channel.send(embed=create_event_embed(event, detailed=True))
            except Exception as exc:
                print(f"[Agenda] Failed to publish event to channel: {exc}")

        label = REMINDER_LABELS.get(reminder, f"{reminder} min")
        await interaction.followup.send(
            f"✅ Event **#{event_id} — {self.title_input.value}** created!\n"
            f"📆 {format_event_date(date_iso)} · 🔔 Reminder: {label}"
        )


class AgendaListView(discord.ui.View):
    def __init__(self, page: int = 0, per_page: int = 10, total: int = 0):
        super().__init__(timeout=AUTO_DELETE_SECONDS)
        self.page = page
        self.per_page = per_page
        self.total = total
        self.message: discord.Message | None = None

    async def on_timeout(self) -> None:
        if self.message:
            try:
                await self.message.delete()
            except discord.NotFound:
                pass

    async def _update(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        data, self.total = await db.get_events(
            limit=self.per_page, offset=self.page * self.per_page
        )
        embed = create_agenda_list_embed(data, self.page, self.total, self.per_page)
        await interaction.edit_original_response(embed=embed, view=self)

    @discord.ui.button(label="⬅️", style=discord.ButtonStyle.primary)
    async def prev_page(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self.page > 0:
            self.page -= 1
            await self._update(interaction)
        else:
            await interaction.response.defer()

    @discord.ui.button(label="➡️", style=discord.ButtonStyle.primary)
    async def next_page(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        total_pages = max(1, (self.total + self.per_page - 1) // self.per_page)
        if self.page < total_pages - 1:
            self.page += 1
            await self._update(interaction)
        else:
            await interaction.response.defer()


class AgendaCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self) -> None:
        self.reminder_check.start()

    async def cog_unload(self) -> None:
        self.reminder_check.cancel()

    @tasks.loop(minutes=1)
    async def reminder_check(self) -> None:
        try:
            events = await db.get_due_reminders()
            for event in events:
                try:
                    event_dt = datetime.strptime(event["event_date"], "%Y-%m-%dT%H:%M")
                    diff = event_dt - datetime.now()
                    if diff.total_seconds() > 0:
                        hours, rem = divmod(int(diff.seconds), 3600)
                        mins = rem // 60
                        parts = []
                        if diff.days > 0:
                            parts.append(f"{diff.days}d")
                        if hours > 0:
                            parts.append(f"{hours}h")
                        parts.append(f"{mins}m")
                        in_str = " ".join(parts)
                    else:
                        in_str = "Now!"
                except Exception:
                    in_str = REMINDER_LABELS.get(
                        event["reminder_minutes"], f"{event['reminder_minutes']} min"
                    )

                embed = discord.Embed(
                    title="🔔 Reminder!",
                    description="───────────────────────",
                    color=discord.Color.from_rgb(243, 156, 18),
                    timestamp=datetime.now(timezone.utc),
                )
                embed.add_field(name="📅 Event", value=event["title"], inline=False)
                embed.add_field(name="📆 Date", value=format_event_date(event["event_date"]), inline=True)
                embed.add_field(name="⏳ Starts in", value=in_str, inline=True)
                if event.get("description"):
                    embed.add_field(name="📝 Description", value=event["description"][:200], inline=False)
                embed.set_footer(text=f"ID: {event['id']}")

                sent = False
                if AGENDA_CHANNEL_ID:
                    try:
                        channel = self.bot.get_channel(int(AGENDA_CHANNEL_ID))
                        if channel:
                            await channel.send("🔔 **Event reminder!**", embed=embed)
                            sent = True
                    except Exception as exc:
                        print(f"[Agenda] Failed to send channel reminder: {exc}")

                try:
                    user = self.bot.get_user(event["author_id"]) or await self.bot.fetch_user(
                        event["author_id"]
                    )
                    if user:
                        await user.send(embed=embed)
                        sent = True
                except Exception as exc:
                    print(f"[Agenda] Failed to send DM reminder: {exc}")

                if sent:
                    await db.mark_notified(event["id"])
        except Exception as exc:
            print(f"[Agenda] Reminder check error: {exc}")

    @reminder_check.before_loop
    async def before_reminder_check(self) -> None:
        await self.bot.wait_until_ready()

    @app_commands.command(name="agenda_add", description=f"Add an event to the agenda (requires {OWNER_ROLE_NAME} role)")
    async def agenda_add(self, interaction: discord.Interaction) -> None:
        if not has_owner_role(interaction):
            await interaction.response.send_message(
                f"❌ You need the **{OWNER_ROLE_NAME}** role to use this command.", ephemeral=True
            )
            return
        await interaction.response.send_modal(AgendaModal(self.bot))

    @app_commands.command(name="agenda", description="List upcoming agenda events")
    async def agenda_list(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        data, total = await db.get_events(limit=10, offset=0)
        embed = create_agenda_list_embed(data, 0, total)
        view = AgendaListView(page=0, total=total)
        msg = await interaction.followup.send(embed=embed, view=view)
        view.message = msg

    @app_commands.command(name="agenda_today", description="Show today's agenda events")
    async def agenda_today(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        today_str = datetime.now().strftime("%Y-%m-%d")
        events = await db.get_events_by_day(today_str)

        embed = discord.Embed(
            title="📍 Today's Agenda",
            description=f"───────────────────────\n📅 **{datetime.now().strftime('%d/%m/%Y')}**\n───────────────────────",
            color=discord.Color.from_rgb(243, 156, 18),
            timestamp=datetime.now(timezone.utc),
        )
        if not events:
            embed.add_field(name="📭 No events", value="Nothing scheduled for today.", inline=False)
        else:
            for ev in events:
                try:
                    hour = datetime.strptime(ev["event_date"], "%Y-%m-%dT%H:%M").strftime("%H:%M")
                except ValueError:
                    hour = "?"
                desc = ev.get("description") or ""
                if len(desc) > 60:
                    desc = desc[:60] + "..."
                desc_line = f"\n{desc}" if desc else ""
                embed.add_field(
                    name=f"🕐 {hour} — {ev['title']}",
                    value=f"ID: #{ev['id']}{desc_line}",
                    inline=False,
                )

        embed.set_footer(text=f"{len(events)} event(s) · ⏳ Auto-deletes in 5 min")
        msg = await interaction.followup.send(embed=embed)
        schedule_auto_delete(msg)

    @app_commands.command(name="agenda_week", description="Show this week's agenda events")
    async def agenda_week(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        now = datetime.now()
        monday = now - timedelta(days=now.weekday())
        sunday = monday + timedelta(days=6)
        events = await db.get_events_by_range(
            monday.strftime("%Y-%m-%dT00:00"), sunday.strftime("%Y-%m-%dT23:59")
        )

        embed = discord.Embed(
            title="📅 Weekly Agenda",
            description=(
                f"───────────────────────\n"
                f"📅 **{monday.strftime('%d/%m')}** — **{sunday.strftime('%d/%m/%Y')}**\n"
                f"───────────────────────"
            ),
            color=discord.Color.from_rgb(52, 152, 219),
            timestamp=datetime.now(timezone.utc),
        )

        day_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        day_emojis = ["📕", "📗", "📘", "📙", "📓", "📔", "📔"]
        today_idx = now.weekday()

        for i in range(7):
            day_prefix = (monday + timedelta(days=i)).strftime("%Y-%m-%d")
            day_events = [e for e in events if e["event_date"].startswith(day_prefix)]
            header = f"{day_emojis[i]} {day_names[i]}" + (" — 📍 TODAY" if i == today_idx else "")
            if day_events:
                lines = []
                for ev in day_events:
                    try:
                        hour = datetime.strptime(ev["event_date"], "%Y-%m-%dT%H:%M").strftime("%H:%M")
                    except ValueError:
                        hour = "?"
                    lines.append(f"`{hour}` │ {ev['title']}")
                embed.add_field(name=header, value="\n".join(lines), inline=False)
            else:
                embed.add_field(name=header, value="*No events*", inline=False)

        embed.set_footer(text=f"{len(events)} event(s) · ⏳ Auto-deletes in 5 min")
        msg = await interaction.followup.send(embed=embed)
        schedule_auto_delete(msg)

    @app_commands.command(name="agenda_view", description="Show details for an agenda event")
    @app_commands.describe(event_id="Event ID")
    async def agenda_view(self, interaction: discord.Interaction, event_id: int) -> None:
        await interaction.response.defer()
        event = await db.get_event(event_id)
        if not event:
            await interaction.followup.send(f"❌ Event **#{event_id}** not found.", ephemeral=True)
            return
        msg = await interaction.followup.send(embed=create_event_embed(event, detailed=True))
        schedule_auto_delete(msg)

    @app_commands.command(name="agenda_delete", description=f"Delete an agenda event (requires {OWNER_ROLE_NAME} role)")
    @app_commands.describe(event_id="Event ID")
    async def agenda_delete(self, interaction: discord.Interaction, event_id: int) -> None:
        if not has_owner_role(interaction):
            await interaction.response.send_message(
                f"❌ You need the **{OWNER_ROLE_NAME}** role to use this command.", ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True)
        if await db.delete_event(event_id):
            await interaction.followup.send(f"🗑️ Event **#{event_id}** deleted!")
        else:
            await interaction.followup.send(f"❌ Event **#{event_id}** not found.")

    @app_commands.command(name="agenda_complete", description=f"Mark an event as completed (requires {OWNER_ROLE_NAME} role)")
    @app_commands.describe(event_id="Event ID")
    async def agenda_complete(self, interaction: discord.Interaction, event_id: int) -> None:
        if not has_owner_role(interaction):
            await interaction.response.send_message(
                f"❌ You need the **{OWNER_ROLE_NAME}** role to use this command.", ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True)
        if await db.complete_event(event_id):
            await interaction.followup.send(f"✅ Event **#{event_id}** marked as completed!")
        else:
            await interaction.followup.send(f"❌ Event **#{event_id}** not found.")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AgendaCog(bot))
