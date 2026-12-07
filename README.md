<<<<<<< HEAD
# Apex Discord Bot (F1 Live Timing, Notes & Agenda)

An asynchronous Discord bot built with `discord.py` that provides real-time Formula 1 race control alerts, F1 season/standings/weather commands, a persistent notes system, a scheduled agenda with automatic reminders, and server member welcome/presence logging.

---

## Features

### Formula 1
- **Real-Time Flag & Safety Car Alerts**: Connects directly to Formula 1's official SignalR Core WebSocket (`livetiming.formula1.com/signalrcore`) during active session windows to push **Yellow Flags**, **Double Yellow Flags**, **Red Flags**, **Safety Car**, **Virtual Safety Car (VSC)**, and **Track Clear** notifications as they happen.
- **Session Start Reminders**: Checks the upcoming F1 schedule every 2 minutes and alerts the configured channel 10 minutes before any session (Practice, Qualifying, Sprint, or Race) begins.
- **Interactive Slash Commands**:
  - `/f1` — Next Grand Prix details with Previous/Next GP navigation buttons.
  - `/f1_calendar` — Paginated full season calendar with Sprint Weekend indicators.
  - `/f1_next_session` — Countdown to the next F1 session.
  - `/f1_drivers` — Current Drivers Championship standings.
  - `/f1_constructors` — Current Constructors Championship standings.
  - `/f1_result` — Latest Grand Prix results (podium, points, DNFs, fastest lap).
  - `/f1_weather` — Current circuit weather for the next Grand Prix.

### Notes
- Persistent SQLite storage with categories (`General`, `Work`, `School`, `Personal`, `F1`), pinning, search, file attachments, and optional channel publishing.
- Role-gated write operations (requires the `Owner` role by default).
- Commands: `/note_new` (modal), `/note_add`, `/note_add_file`, `/notes` (paginated), `/notes_category`, `/note`, `/note_edit`, `/note_delete`, `/note_pin`, `/note_search`.

### Agenda & Reminders
- Persistent SQLite event scheduler with customizable lead-time reminders (`10 min`, `30 min`, `1 hour`, `2 hours`, `1 day`).
- Background task checks due events every minute and sends reminders both to the configured agenda channel and via Direct Message to the event author.
- Commands: `/agenda_add` (modal), `/agenda` (paginated), `/agenda_today`, `/agenda_week`, `/agenda_view`, `/agenda_delete`, `/agenda_complete`.

### Server Management
- `/help` — Command overview.
- Automatic welcome embeds on `on_member_join`.
- Join/leave audit logs (account creation date, server tenure, roles) in the log channel.

---

## How It Works

1. **Event-Driven Architecture (`bot.py`)**:
   - Subclasses `commands.Bot` (`ServerBot`) with a shared `aiohttp.ClientSession` reused across all HTTP and WebSocket calls.
   - Loads modular cogs from `cogs/` (`f1`, `notes`, `agenda`, `general`) and syncs slash commands to the target guild (or globally if `GUILD_ID` is omitted).
2. **Real-Time F1 Flag Stream (`services/f1_live.py`)**:
   - During the week, the live worker sleeps and refreshes the season schedule from Jolpica-F1 (cached for 6 hours).
   - When a session window opens (from 15 minutes before start up to 4 hours after start), `F1SignalRClient` negotiates a SignalR Core token at `https://livetiming.formula1.com/signalrcore/negotiate?negotiateVersion=1`, connects over WebSocket (`wss://`), completes the JSON handshake, and subscribes to `RaceControlMessages`, `TrackStatus`, and `SessionInfo`.
   - Incoming live frames (`type: 1`, target `feed`) are parsed and dispatched to Discord immediately without polling delays, with automatic reconnect backoff and session-scoped deduplication.
3. **Non-Blocking Persistence (`database.py`)**:
   - SQLite operations run inside `asyncio.to_thread` so database queries never block Discord's async event loop.
   - If `/data` exists (such as in Docker), the database defaults to `/data/bot.db`; otherwise it uses `./bot.db` (override via `DB_PATH`).

---

## Tech Stack & APIs

- **Language & Runtime**: Python 3.11+ (`asyncio`, `sqlite3`, `zoneinfo`)
- **Libraries**:
  - [`discord.py`](https://github.com/Rapptz/discord.py) (`>=2.3.0`) — Discord Gateway, Slash Commands, Views, Modals, and background `tasks.loop`.
  - [`aiohttp`](https://docs.aiohttp.org/) (`>=3.9.0`) — Async HTTP client and SignalR Core WebSocket client.
  - [`python-dotenv`](https://github.com/theskumar/python-dotenv) (`>=1.0.0`) — Environment variable loading from `.env`.
  - [`tzdata`](https://pypi.org/project/tzdata/) (`>=2024.1`) — IANA timezone database for cross-platform `zoneinfo` DST support.
- **External APIs (all free, no API key required)**:
  - **Formula 1 Live Timing (SignalR Core)** — `livetiming.formula1.com/signalrcore` for real-time race control flags, Safety Car, and VSC messages.
  - **Jolpica-F1 API** (Ergast successor) — `api.jolpi.ca/ergast/f1` for race calendar, session times, standings, and race results.
  - **Open-Meteo API** — `api.open-meteo.com/v1/forecast` for live circuit weather forecasts.
- **Infrastructure**: Docker & Docker Compose with persistent volume storage at `/data`.

---

## Project Structure

```text
.
├── bot.py                  # Entrypoint, ServerBot setup, cog loader
├── config.py               # Environment configuration and constants
├── database.py             # Async-wrapped SQLite schema and CRUD operations
├── utils.py                # Role checks, auto-delete scheduler, countdown formatter
├── services/
│   ├── f1_api.py           # Jolpica-F1 (cached) and Open-Meteo async clients
│   └── f1_live.py          # F1 SignalR Core WebSocket client for live flags/SC
├── cogs/
│   ├── f1.py               # F1 commands, views, session alerts, and live flag worker
│   ├── notes.py            # Notes commands, modal form, and pagination view
│   ├── agenda.py           # Agenda commands, modal form, pagination, and reminders
│   └── general.py          # /help command and member join/leave event listeners
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── .env.example
└── .gitignore
```

---

## Setup & Deployment

### Prerequisites
- A Discord Bot token from the [Discord Developer Portal](https://discord.com/developers/applications) with **Server Members Intent** and **Message Content Intent** enabled.
- Python 3.11+ (or Docker).

### 1. Configure Environment Variables
Copy `.env.example` to `.env` and fill in your values:

```bash
cp .env.example .env
```

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `DISCORD_TOKEN` | Yes | — | Your Discord bot token |
| `GUILD_ID` | No | `0` | Target server ID for instant slash command sync (syncs globally if omitted) |
| `WELCOME_CHANNEL_ID` | No | `""` | Channel ID for member welcome embeds |
| `LOG_CHANNEL_ID` | No | `""` | Channel ID for member join/leave logs |
| `F1_NOTIFICATIONS_CHANNEL_ID` | No | `""` | Channel ID for F1 session and live flag alerts |
| `NOTES_CHANNEL_ID` | No | `""` | Channel ID where new/edited notes are published |
| `AGENDA_CHANNEL_ID` | No | `""` | Channel ID for new events and agenda reminders |
| `F1_FAN_ROLE_NAME` | No | `F1 Fan` | Role mentioned on F1 session alerts and Red Flag / SC / Double Yellow events |
| `OWNER_ROLE_NAME` | No | `Owner` | Role required to create, edit, pin, or delete notes and agenda events |
| `TIMEZONE` | No | `UTC` | IANA timezone for displayed F1 times (e.g., `Europe/Lisbon`, `America/New_York`) |
| `DB_PATH` | No | `/data/bot.db` or `./bot.db` | Custom SQLite database file path |

### 2. Run Locally

```bash
pip install -r requirements.txt
python bot.py
```

### 3. Run with Docker Compose

```bash
docker compose up -d --build
```
=======
# PersonalDiscorBot-DrGrazegmanBot
>>>>>>> fef26f9af3b70f4fb10437bec05c7eaedbbdeb49
