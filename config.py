import os
from datetime import timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from dotenv import load_dotenv

load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "")
GUILD_ID = int(os.getenv("GUILD_ID", "0"))

WELCOME_CHANNEL_ID = os.getenv("WELCOME_CHANNEL_ID", "")
LOG_CHANNEL_ID = os.getenv("LOG_CHANNEL_ID", "")
F1_NOTIFICATIONS_CHANNEL_ID = os.getenv("F1_NOTIFICATIONS_CHANNEL_ID", "")
NOTES_CHANNEL_ID = os.getenv("NOTES_CHANNEL_ID", "")
AGENDA_CHANNEL_ID = os.getenv("AGENDA_CHANNEL_ID", "")

F1_FAN_ROLE_NAME = os.getenv("F1_FAN_ROLE_NAME", "F1 Fan")
OWNER_ROLE_NAME = os.getenv("OWNER_ROLE_NAME", "Owner")

def _load_timezone(name: str) -> tuple[str, tzinfo]:
    if name.upper() == "UTC":
        return "UTC", timezone.utc
    try:
        return name, ZoneInfo(name)
    except ZoneInfoNotFoundError:
        print(f"[Config] Timezone '{name}' not found (install tzdata); falling back to UTC.")
        return "UTC", timezone.utc


TIMEZONE_NAME, LOCAL_TZ = _load_timezone(os.getenv("TIMEZONE", "UTC"))

F1_API_BASE = "https://api.jolpi.ca/ergast/f1"
F1_LIVE_BASE = "https://livetiming.formula1.com/signalrcore"
OPEN_METEO_API = "https://api.open-meteo.com/v1/forecast"

F1_CACHE_EXPIRATION = timedelta(hours=6)
AUTO_DELETE_SECONDS = 300

_default_db = (
    "/data/bot.db"
    if os.path.isdir("/data")
    else os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot.db")
)
DB_PATH = os.getenv("DB_PATH", _default_db)
