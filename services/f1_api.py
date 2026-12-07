import asyncio
from datetime import datetime, timezone
import aiohttp
from config import F1_API_BASE, F1_CACHE_EXPIRATION, OPEN_METEO_API

_races_cache: dict[int, tuple[list[dict], datetime]] = {}
_cache_lock = asyncio.Lock()


def parse_f1_datetime(date_str: str, time_str: str) -> datetime:
    try:
        normalized_time = time_str if time_str.endswith("Z") else f"{time_str}Z"
        dt = datetime.strptime(f"{date_str}T{normalized_time}", "%Y-%m-%dT%H:%M:%SZ")
        return dt.replace(tzinfo=timezone.utc)
    except ValueError:
        dt = datetime.strptime(date_str, "%Y-%m-%d").replace(hour=23, minute=59, second=59)
        return dt.replace(tzinfo=timezone.utc)


def get_next_f1_race(races: list[dict]) -> dict | None:
    now = datetime.now(timezone.utc)
    for race in races:
        race_dt = parse_f1_datetime(race["date"], race.get("time", "00:00:00Z"))
        if race_dt > now:
            return race
    return None


def get_all_sessions(race: dict) -> list[tuple[str, datetime]]:
    sessions: list[tuple[str, datetime]] = []

    if "date" in race and "time" in race:
        sessions.append(("🏁 Race", parse_f1_datetime(race["date"], race["time"])))
    if "Qualifying" in race:
        q = race["Qualifying"]
        sessions.append(("⏱️ Qualifying", parse_f1_datetime(q["date"], q["time"])))
    if "Sprint" in race:
        s = race["Sprint"]
        sessions.append(("🏎️ Sprint", parse_f1_datetime(s["date"], s["time"])))
    if "SprintQualifying" in race:
        sq = race["SprintQualifying"]
        sessions.append(("⏱️ Sprint Qualifying", parse_f1_datetime(sq["date"], sq["time"])))

    for key, label in [("FirstPractice", "FP1"), ("SecondPractice", "FP2"), ("ThirdPractice", "FP3")]:
        if key in race:
            p = race[key]
            sessions.append((f"🔧 {label}", parse_f1_datetime(p["date"], p["time"])))

    sessions.sort(key=lambda item: item[1])
    return sessions


def is_session_window_active(races: list[dict]) -> bool:
    """Return True if an F1 session starts within 15 min or started within the last 4 hours."""
    now = datetime.now(timezone.utc)
    for race in races:
        for _, dt in get_all_sessions(race):
            elapsed = (now - dt).total_seconds()
            if -900 <= elapsed <= 14400:
                return True
    return False


async def fetch_f1_races(http: aiohttp.ClientSession, season: int | None = None) -> list[dict]:
    if season is None:
        season = datetime.now(timezone.utc).year

    async with _cache_lock:
        cached = _races_cache.get(season)
        if cached:
            races, last_update = cached
            if datetime.now(timezone.utc) - last_update < F1_CACHE_EXPIRATION:
                return races

        try:
            url = f"{F1_API_BASE}/{season}.json"
            async with http.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                resp.raise_for_status()
                data = await resp.json()
            races = data["MRData"]["RaceTable"]["Races"]
            _races_cache[season] = (races, datetime.now(timezone.utc))
            return races
        except Exception as exc:
            print(f"[F1 API] Failed to fetch calendar: {exc}")
            return cached[0] if cached else []


async def fetch_f1_standings(
    http: aiohttp.ClientSession, standings_type: str = "drivers", season: str = "current"
) -> dict | list:
    endpoint = "driverStandings.json" if standings_type == "drivers" else "constructorStandings.json"
    try:
        url = f"{F1_API_BASE}/{season}/{endpoint}"
        async with http.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
            resp.raise_for_status()
            data = await resp.json()
        standings_lists = data["MRData"]["StandingsTable"]["StandingsLists"]
        return standings_lists[0] if standings_lists else []
    except Exception as exc:
        print(f"[F1 API] Failed to fetch standings: {exc}")
        return []


async def fetch_f1_last_result(http: aiohttp.ClientSession) -> dict | None:
    try:
        url = f"{F1_API_BASE}/current/last/results.json"
        async with http.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
            resp.raise_for_status()
            data = await resp.json()
        races = data["MRData"]["RaceTable"]["Races"]
        return races[0] if races else None
    except Exception as exc:
        print(f"[F1 API] Failed to fetch last race result: {exc}")
        return None


async def fetch_circuit_weather(http: aiohttp.ClientSession, lat: str, lon: str) -> dict | None:
    try:
        url = (
            f"{OPEN_METEO_API}?"
            f"latitude={lat}&longitude={lon}"
            f"&current=temperature_2m,relative_humidity_2m,rain,wind_speed_10m,wind_direction_10m,weather_code"
            f"&timezone=auto"
        )
        async with http.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
            resp.raise_for_status()
            return await resp.json()
    except Exception as exc:
        print(f"[Weather API] Failed to fetch circuit weather: {exc}")
        return None
