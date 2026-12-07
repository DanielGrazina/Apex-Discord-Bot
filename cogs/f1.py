import asyncio
from datetime import datetime, timedelta, timezone
import discord
from discord import app_commands
from discord.ext import commands, tasks
from config import (
    AUTO_DELETE_SECONDS,
    F1_FAN_ROLE_NAME,
    F1_NOTIFICATIONS_CHANNEL_ID,
    LOCAL_TZ,
    TIMEZONE_NAME,
)
from services.f1_api import (
    fetch_circuit_weather,
    fetch_f1_last_result,
    fetch_f1_races,
    fetch_f1_standings,
    get_all_sessions,
    get_next_f1_race,
    is_session_window_active,
    parse_f1_datetime,
)
from services.f1_live import F1SignalRClient, RaceControlFlag, _parse_utc
from utils import format_countdown, schedule_auto_delete

WEATHER_CODES = {
    0: "☀️ Clear sky",
    1: "🌤️ Mainly clear",
    2: "⛅ Partly cloudy",
    3: "☁️ Overcast",
    45: "🌫️ Fog",
    48: "🌫️ Depositing rime fog",
    51: "🌦️ Light drizzle",
    53: "🌦️ Moderate drizzle",
    55: "🌧️ Dense drizzle",
    61: "🌧️ Slight rain",
    63: "🌧️ Moderate rain",
    65: "🌧️ Heavy rain",
    71: "🌨️ Slight snow",
    73: "🌨️ Moderate snow",
    75: "🌨️ Heavy snow",
    80: "🌦️ Slight rain showers",
    81: "🌧️ Moderate rain showers",
    82: "⛈️ Violent rain showers",
    95: "⛈️ Thunderstorm",
    96: "⛈️ Thunderstorm with slight hail",
    99: "⛈️ Thunderstorm with heavy hail",
}

WIND_DIRECTIONS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


def create_race_embed(race: dict, show_countdown: bool = True) -> discord.Embed:
    circuit = race["Circuit"]
    location = circuit["Location"]
    is_sprint = "Sprint" in race

    embed = discord.Embed(
        title=f"🏎️ Round {race['round']} — {race['raceName']}",
        description=(
            f"📍 **{circuit['circuitName']}**\n"
            f"🌍 {location['locality']}, {location['country']}"
            + ("\n⚡ **Sprint Weekend**" if is_sprint else "")
        ),
        color=discord.Color.red(),
        url=race.get("url", ""),
    )

    now = datetime.now(timezone.utc)
    for label, dt in get_all_sessions(race):
        local_dt = dt.astimezone(LOCAL_TZ)
        time_str = local_dt.strftime("%a %d/%m at %H:%M")
        if show_countdown and dt > now:
            value = f"{time_str}\n⏳ In **{format_countdown(dt)}**"
        elif dt <= now:
            value = f"~~{time_str}~~ ✅"
        else:
            value = time_str
        embed.add_field(name=label, value=value, inline=True)

    embed.set_footer(text=f"🕐 Times in {TIMEZONE_NAME}")
    return embed


def create_calendar_embed(races: list[dict], page: int = 0) -> tuple[discord.Embed, int]:
    per_page = 6
    total_pages = max(1, (len(races) + per_page - 1) // per_page)
    page = max(0, min(page, total_pages - 1))
    start = page * per_page
    page_races = races[start : start + per_page]

    now = datetime.now(timezone.utc)
    embed = discord.Embed(
        title=f"🏆 F1 Calendar {races[0]['season']}",
        description=f"Page {page + 1}/{total_pages}",
        color=discord.Color.red(),
    )

    for race in page_races:
        race_dt = parse_f1_datetime(race["date"], race.get("time", "00:00:00Z"))
        local_dt = race_dt.astimezone(LOCAL_TZ)
        status = "✅" if race_dt < now else "⏳"
        sprint_tag = " ⚡" if "Sprint" in race else ""
        location = race["Circuit"]["Location"]

        embed.add_field(
            name=f"R{race['round']} {status} {race['raceName']}{sprint_tag}",
            value=(
                f"📍 {location['locality']}, {location['country']}\n"
                f"🗓️ {local_dt.strftime('%d/%m/%Y')} at {local_dt.strftime('%H:%M')}"
            ),
            inline=True,
        )

    embed.set_footer(text=f"⚡ = Sprint Weekend | 🕐 Times in {TIMEZONE_NAME}")
    return embed, total_pages


def create_drivers_standings_embed(data: dict) -> discord.Embed:
    medals = {"1": "🥇", "2": "🥈", "3": "🥉"}
    embed = discord.Embed(
        title=f"🏆 F1 Drivers Championship {data.get('season', '?')}",
        description=f"After round **{data.get('round', '?')}**",
        color=discord.Color.gold(),
    )

    lines = []
    for entry in data.get("DriverStandings", [])[:20]:
        pos = entry["position"]
        medal = medals.get(pos, f"`{pos.rjust(2)}.`")
        driver = entry["Driver"]
        name = f"{driver['givenName']} {driver['familyName']}"
        team = entry["Constructors"][0]["name"] if entry.get("Constructors") else "?"
        wins = entry["wins"]
        wins_str = f" 🏁{wins}" if int(wins) > 0 else ""
        lines.append(f"{medal} **{name}** ({team}) — `{entry['points']} pts`{wins_str}")

    embed.description += "\n\n" + "\n".join(lines)
    embed.set_footer(text="⏳ Auto-deletes in 5 min")
    embed.timestamp = datetime.now(timezone.utc)
    return embed


def create_constructors_standings_embed(data: dict) -> discord.Embed:
    medals = {"1": "🥇", "2": "🥈", "3": "🥉"}
    embed = discord.Embed(
        title=f"🏗️ F1 Constructors Championship {data.get('season', '?')}",
        description=f"After round **{data.get('round', '?')}**",
        color=discord.Color.dark_gold(),
    )

    lines = []
    for entry in data.get("ConstructorStandings", []):
        pos = entry["position"]
        medal = medals.get(pos, f"`{pos.rjust(2)}.`")
        wins = entry["wins"]
        wins_str = f" 🏁{wins}" if int(wins) > 0 else ""
        lines.append(
            f"{medal} **{entry['Constructor']['name']}** — `{entry['points']} pts`{wins_str}"
        )

    embed.description += "\n\n" + "\n".join(lines)
    embed.set_footer(text="⏳ Auto-deletes in 5 min")
    embed.timestamp = datetime.now(timezone.utc)
    return embed


def create_result_embed(race_data: dict) -> discord.Embed:
    medals = {"1": "🥇", "2": "🥈", "3": "🥉"}
    results = race_data.get("Results", [])

    embed = discord.Embed(
        title=f"🏁 Result — R{race_data['round']} {race_data['raceName']}",
        description=f"📍 **{race_data['Circuit']['circuitName']}** · {race_data['season']}",
        color=discord.Color.dark_red(),
        url=race_data.get("url", ""),
    )

    podium_lines = []
    for r in results[:3]:
        pos = r["position"]
        driver = r["Driver"]
        time_str = r.get("Time", {}).get("time", "N/A")
        podium_lines.append(
            f"{medals.get(pos, pos)} **{driver['givenName']} {driver['familyName']}** "
            f"({r['Constructor']['name']})\n　　⏱️ {time_str} · Grid: P{r.get('grid', '?')}"
        )
    embed.add_field(name="🏆 Podium", value="\n".join(podium_lines), inline=False)

    points_lines = []
    for r in results[3:10]:
        status_icon = "🔴" if r.get("status") == "Retired" else ""
        points_lines.append(
            f"`P{r['position'].rjust(2)}` {r['Driver']['familyName']} "
            f"({r['Constructor']['name']}) · `{r['points']}pts` {status_icon}"
        )
    if points_lines:
        embed.add_field(name="📊 Points (P4–P10)", value="\n".join(points_lines), inline=False)

    other_lines = []
    for r in results[10:]:
        pos = r["position"]
        name = r["Driver"]["familyName"]
        status = r.get("status", "Finished")
        if status in ("Retired", "Did not finish"):
            other_lines.append(f"~~`P{pos.rjust(2)}` {name}~~ 🔴 DNF")
        elif "Lapped" in status:
            other_lines.append(f"`P{pos.rjust(2)}` {name} · 🔵 {status}")
        else:
            other_lines.append(f"`P{pos.rjust(2)}` {name}")
    if other_lines:
        embed.add_field(name="📋 Rest of Grid", value="\n".join(other_lines), inline=False)

    for r in results:
        fl = r.get("FastestLap", {})
        if fl.get("rank") == "1":
            driver = r["Driver"]
            embed.add_field(
                name="⚡ Fastest Lap",
                value=(
                    f"**{driver['givenName']} {driver['familyName']}** · "
                    f"{fl.get('Time', {}).get('time', 'N/A')} (lap {fl.get('lap', '?')})"
                ),
                inline=False,
            )
            break

    embed.set_footer(text="⏳ Auto-deletes in 5 min")
    embed.timestamp = datetime.now(timezone.utc)
    return embed


class F1CalendarView(discord.ui.View):
    def __init__(self, races: list[dict], page: int = 0):
        super().__init__(timeout=AUTO_DELETE_SECONDS)
        self.races = races
        self.page = page
        self.total_pages = max(1, (len(races) + 5) // 6)
        self.message: discord.Message | None = None

    async def on_timeout(self) -> None:
        if self.message:
            try:
                await self.message.delete()
            except discord.NotFound:
                pass

    async def _update(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        embed, _ = create_calendar_embed(self.races, self.page)
        await interaction.edit_original_response(embed=embed, view=self)

    @discord.ui.button(label="⬅️", style=discord.ButtonStyle.primary)
    async def prev_page(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self.page > 0:
            self.page -= 1
        await self._update(interaction)

    @discord.ui.button(label="➡️", style=discord.ButtonStyle.primary)
    async def next_page(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self.page < self.total_pages - 1:
            self.page += 1
        await self._update(interaction)


class F1RaceNavView(discord.ui.View):
    def __init__(self, races: list[dict], current_index: int):
        super().__init__(timeout=AUTO_DELETE_SECONDS)
        self.races = races
        self.current_index = current_index
        self.message: discord.Message | None = None

    async def on_timeout(self) -> None:
        if self.message:
            try:
                await self.message.delete()
            except discord.NotFound:
                pass

    async def _update(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        embed = create_race_embed(self.races[self.current_index])
        await interaction.edit_original_response(embed=embed, view=self)

    @discord.ui.button(label="⬅️ Previous GP", style=discord.ButtonStyle.secondary)
    async def prev_race(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self.current_index > 0:
            self.current_index -= 1
        await self._update(interaction)

    @discord.ui.button(label="➡️ Next GP", style=discord.ButtonStyle.secondary)
    async def next_race(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self.current_index < len(self.races) - 1:
            self.current_index += 1
        await self._update(interaction)


class F1Cog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.notified_sessions: set[str] = set()
        self._notified_year: int = datetime.now(timezone.utc).year
        self._latest_races: list[dict] = []
        self._live_task: asyncio.Task | None = None

    async def cog_load(self) -> None:
        if F1_NOTIFICATIONS_CHANNEL_ID:
            self.session_notification_check.start()
            self._live_task = asyncio.create_task(self._live_flag_worker())

    async def cog_unload(self) -> None:
        self.session_notification_check.cancel()
        if self._live_task and not self._live_task.done():
            self._live_task.cancel()

    async def _send_flag_alert(self, event: RaceControlFlag) -> None:
        if not F1_NOTIFICATIONS_CHANNEL_ID:
            return
        channel = self.bot.get_channel(int(F1_NOTIFICATIONS_CHANNEL_ID))
        if not channel:
            return

        embed = discord.Embed(
            title=f"🚨 {event.emoji} {event.label}",
            color=event.color,
            timestamp=datetime.now(timezone.utc),
        )
        if event.message:
            embed.description = f"```{event.message}```"
        if event.lap:
            embed.add_field(name="🔢 Lap", value=str(event.lap), inline=True)
        if event.driver_number:
            embed.add_field(name="🏎️ Car #", value=str(event.driver_number), inline=True)
        if event.scope:
            embed.add_field(name="📍 Scope", value=event.scope, inline=True)

        parsed_dt = _parse_utc(event.utc_str)
        if parsed_dt:
            local_time = parsed_dt.astimezone(LOCAL_TZ).strftime("%H:%M:%S")
            embed.set_footer(text=f"🕐 {local_time} ({TIMEZONE_NAME}) · F1 Live Timing")
        else:
            embed.set_footer(text="F1 Live Timing")

        f1_role = discord.utils.get(channel.guild.roles, name=F1_FAN_ROLE_NAME)
        mention = f"{f1_role.mention} " if f1_role and event.should_mention else ""

        await channel.send(
            f"{mention}⚑ **{event.emoji} {event.label}**",
            embed=embed,
            allowed_mentions=discord.AllowedMentions(roles=True, everyone=False),
        )

    async def _live_flag_worker(self) -> None:
        await self.bot.wait_until_ready()
        http = await self.bot.get_http_session()
        client = F1SignalRClient(http=http, on_flag=self._send_flag_alert)

        while not self.bot.is_closed():
            try:
                self._latest_races = await fetch_f1_races(http)
                if self._latest_races and is_session_window_active(self._latest_races):
                    await client.listen_until_stopped(
                        lambda: not self.bot.is_closed() and is_session_window_active(self._latest_races)
                    )
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                print(f"[F1 Live] Worker error: {exc}")
                await asyncio.sleep(30)

    @tasks.loop(minutes=2)
    async def session_notification_check(self) -> None:
        if not F1_NOTIFICATIONS_CHANNEL_ID:
            return

        channel = self.bot.get_channel(int(F1_NOTIFICATIONS_CHANNEL_ID))
        if not channel:
            return

        now = datetime.now(timezone.utc)
        if now.year != self._notified_year:
            self.notified_sessions.clear()
            self._notified_year = now.year

        http = await self.bot.get_http_session()
        races = await fetch_f1_races(http)
        if not races:
            return
        self._latest_races = races

        alert_window = timedelta(minutes=10)
        f1_role = discord.utils.get(channel.guild.roles, name=F1_FAN_ROLE_NAME)
        role_mention = f1_role.mention if f1_role else "@here"

        for race in races:
            for label, dt in get_all_sessions(race):
                session_key = f"{race['round']}_{label}_{dt.isoformat()}"
                if session_key in self.notified_sessions:
                    continue

                time_until = dt - now
                if timedelta(0) < time_until <= alert_window:
                    self.notified_sessions.add(session_key)
                    local_dt = dt.astimezone(LOCAL_TZ)

                    embed = discord.Embed(
                        title="🚨 F1 Session Starting Soon!",
                        color=discord.Color.red(),
                    )
                    embed.add_field(name="🏆 Grand Prix", value=race["raceName"], inline=True)
                    embed.add_field(name="🎯 Session", value=label, inline=True)
                    embed.add_field(name="🕐 Start", value=local_dt.strftime("%H:%M"), inline=True)
                    embed.add_field(name="⏳ Starts in", value=f"**{format_countdown(dt)}**", inline=False)
                    embed.set_footer(text=f"🕐 Times in {TIMEZONE_NAME}")

                    await channel.send(
                        f"{role_mention} 🏎️ **F1 Alert!**",
                        embed=embed,
                        allowed_mentions=discord.AllowedMentions(roles=True, everyone=True),
                    )

    @session_notification_check.before_loop
    async def before_session_check(self) -> None:
        await self.bot.wait_until_ready()

    @app_commands.command(name="f1", description="Show details for the next Formula 1 Grand Prix")
    async def f1(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        http = await self.bot.get_http_session()
        races = await fetch_f1_races(http)
        if not races:
            await interaction.followup.send("❌ Failed to fetch the F1 calendar.", ephemeral=True)
            return

        next_race = get_next_f1_race(races)
        if not next_race:
            await interaction.followup.send("🏁 The F1 season has ended!", ephemeral=True)
            return

        race_index = next((i for i, r in enumerate(races) if r["round"] == next_race["round"]), 0)
        view = F1RaceNavView(races, race_index)
        msg = await interaction.followup.send(embed=create_race_embed(next_race), view=view)
        view.message = msg

    @app_commands.command(name="f1_calendar", description="Show the full Formula 1 season calendar")
    async def f1_calendar(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        http = await self.bot.get_http_session()
        races = await fetch_f1_races(http)
        if not races:
            await interaction.followup.send("❌ Failed to fetch the F1 calendar.", ephemeral=True)
            return

        next_race = get_next_f1_race(races)
        start_page = 0
        if next_race:
            race_index = next((i for i, r in enumerate(races) if r["round"] == next_race["round"]), 0)
            start_page = race_index // 6

        embed, _ = create_calendar_embed(races, start_page)
        view = F1CalendarView(races, start_page)
        msg = await interaction.followup.send(embed=embed, view=view)
        view.message = msg

    @app_commands.command(name="f1_next_session", description="Show the next upcoming F1 session")
    async def f1_next_session(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        http = await self.bot.get_http_session()
        races = await fetch_f1_races(http)
        if not races:
            await interaction.followup.send("❌ Failed to fetch the F1 calendar.", ephemeral=True)
            return

        now = datetime.now(timezone.utc)
        for race in races:
            for label, dt in get_all_sessions(race):
                if dt > now:
                    local_dt = dt.astimezone(LOCAL_TZ)
                    embed = discord.Embed(title="🏎️ Next F1 Session", color=discord.Color.red())
                    embed.add_field(name="🏆 Grand Prix", value=race["raceName"], inline=False)
                    embed.add_field(name="📍 Circuit", value=race["Circuit"]["circuitName"], inline=False)
                    embed.add_field(name="🎯 Session", value=label, inline=True)
                    embed.add_field(name="🗓️ Date/Time", value=local_dt.strftime("%a %d/%m at %H:%M"), inline=True)
                    embed.add_field(name="⏳ Starts in", value=f"**{format_countdown(dt)}**", inline=True)
                    embed.set_footer(text=f"🕐 Times in {TIMEZONE_NAME} │ ⏳ Auto-deletes in 5 min")

                    msg = await interaction.followup.send(embed=embed)
                    schedule_auto_delete(msg)
                    return

        await interaction.followup.send("🏁 No upcoming F1 sessions left this season!", ephemeral=True)

    @app_commands.command(name="f1_drivers", description="Show current F1 Drivers Championship standings")
    async def f1_drivers(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        http = await self.bot.get_http_session()
        data = await fetch_f1_standings(http, "drivers")
        if not data:
            await interaction.followup.send("❌ Failed to fetch driver standings.", ephemeral=True)
            return
        msg = await interaction.followup.send(embed=create_drivers_standings_embed(data))
        schedule_auto_delete(msg)

    @app_commands.command(name="f1_constructors", description="Show current F1 Constructors Championship standings")
    async def f1_constructors(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        http = await self.bot.get_http_session()
        data = await fetch_f1_standings(http, "constructors")
        if not data:
            await interaction.followup.send("❌ Failed to fetch constructor standings.", ephemeral=True)
            return
        msg = await interaction.followup.send(embed=create_constructors_standings_embed(data))
        schedule_auto_delete(msg)

    @app_commands.command(name="f1_result", description="Show the result of the latest F1 Grand Prix")
    async def f1_result(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        http = await self.bot.get_http_session()
        race_data = await fetch_f1_last_result(http)
        if not race_data:
            await interaction.followup.send("❌ Failed to fetch the latest race result.", ephemeral=True)
            return
        msg = await interaction.followup.send(embed=create_result_embed(race_data))
        schedule_auto_delete(msg)

    @app_commands.command(name="f1_weather", description="Show live weather conditions at the next GP circuit")
    async def f1_weather(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        http = await self.bot.get_http_session()
        races = await fetch_f1_races(http)
        if not races:
            await interaction.followup.send("❌ Failed to fetch the F1 calendar.", ephemeral=True)
            return

        next_race = get_next_f1_race(races)
        if not next_race:
            await interaction.followup.send("🏁 The F1 season has ended!", ephemeral=True)
            return

        circuit = next_race["Circuit"]
        location = circuit["Location"]
        weather = await fetch_circuit_weather(http, location["lat"], location["long"])
        if not weather or "current" not in weather:
            await interaction.followup.send("❌ Failed to fetch weather data.", ephemeral=True)
            return

        current = weather["current"]
        code = current.get("weather_code", 0)
        wind_deg = current.get("wind_direction_10m", 0)
        wind_dir = (
            WIND_DIRECTIONS[int((wind_deg + 22.5) / 45) % 8]
            if isinstance(wind_deg, (int, float))
            else "?"
        )

        embed = discord.Embed(
            title=f"🌤️ Weather — {next_race['raceName']}",
            description=(
                f"📍 **{circuit['circuitName']}**\n"
                f"🌍 {location['locality']}, {location['country']}\n"
                f"───────────────────────\n"
                f"**{WEATHER_CODES.get(code, f'Code {code}')}**"
            ),
            color=discord.Color.blue(),
            timestamp=datetime.now(timezone.utc),
        )
        embed.add_field(name="🌡️ Temperature", value=f"**{current.get('temperature_2m', '?')}°C**", inline=True)
        embed.add_field(name="💧 Humidity", value=f"**{current.get('relative_humidity_2m', '?')}%**", inline=True)
        embed.add_field(name="🌧️ Rain", value=f"**{current.get('rain', 0)} mm**", inline=True)
        embed.add_field(
            name="💨 Wind",
            value=f"**{current.get('wind_speed_10m', '?')} km/h** {wind_dir}",
            inline=True,
        )
        embed.set_footer(text="Source: Open-Meteo · ⏳ Auto-deletes in 5 min")

        msg = await interaction.followup.send(embed=embed)
        schedule_auto_delete(msg)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(F1Cog(bot))
