from datetime import datetime, timedelta

import requests

from config import DEFAULT_CITY
from memory.store import (
    create_note,
    create_reminder,
    delete_fact,
    get_all_facts,
    get_fact,
    get_pending_reminders,
    remove_note,
    remove_reminder,
    save_fact,
    search_notes,
)

# WMO weather code descriptions for Open-Meteo
_WEATHER_CODES: dict[int, str] = {
    0: "clear sky",
    1: "mainly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "foggy",
    48: "icy fog",
    51: "light drizzle",
    53: "moderate drizzle",
    55: "heavy drizzle",
    61: "light rain",
    63: "moderate rain",
    65: "heavy rain",
    71: "light snow",
    73: "moderate snow",
    75: "heavy snow",
    80: "light rain showers",
    81: "moderate rain showers",
    82: "heavy rain showers",
    95: "thunderstorms",
    96: "thunderstorms with hail",
    99: "heavy thunderstorms with hail",
}


# --- Long-Term Memory Tools ---

def remember_fact(key: str, value: str) -> str:
    """Save a permanent personal fact or preference (e.g., key='home_city', value='Imphal')."""
    if not key.strip() or not value.strip():
        return "Both a topic key and a value are required to save a memory."
    save_fact(key, value)
    return f"Saved to long-term memory: {key.strip().lower()} is {value.strip()}."


def forget_fact(key: str) -> str:
    """Delete a saved long-term memory fact by its key."""
    if delete_fact(key):
        return f"Forgot {key.strip().lower()} from long-term memory."
    return f"I didn't have anything saved under {key.strip().lower()}."


def list_memories() -> str:
    """List all saved long-term memory facts about the user."""
    facts = get_all_facts()
    if not facts:
        return "I don't have any long-term memories saved yet."
    summary = "; ".join(f"{k} is {v}" for k, v in facts.items())
    return f"Here is what I remember: {summary}."


# --- Notes Tools ---

def add_note(title: str, content: str) -> str:
    """Save a new note with a short title and body text."""
    if not title.strip() or not content.strip():
        return "Please provide both a title and content for the note."
    note_id = create_note(title, content)
    return f"Saved note {note_id} titled {title.strip()}."


def get_notes(query: str = "") -> str:
    """Read saved notes. Pass an optional search keyword in query, or leave empty for recent notes."""
    notes = search_notes(query)
    if not notes:
        return "No matching notes found." if query.strip() else "You don't have any saved notes yet."
    parts = [f"Note {n['id']}, {n['title']}: {n['content']}" for n in notes[:5]]
    return " ".join(parts)


def delete_note(note_id: int) -> str:
    """Delete a saved note by its numeric ID."""
    if remove_note(int(note_id)):
        return f"Deleted note {note_id}."
    return f"Could not find note {note_id}."


# --- Reminders Tools ---

def _parse_reminder_time(minutes_from_now: int, remind_at: str) -> datetime | None:
    now = datetime.now()
    if minutes_from_now > 0:
        return now + timedelta(minutes=minutes_from_now)

    cleaned = remind_at.strip()
    if not cleaned:
        return None

    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue

    # Accept 24-hour "HH:MM" for today (or tomorrow if the time already passed)
    try:
        parsed_time = datetime.strptime(cleaned, "%H:%M").time()
        candidate = datetime.combine(now.date(), parsed_time)
        if candidate <= now:
            candidate += timedelta(days=1)
        return candidate
    except ValueError:
        return None


def set_reminder(message: str, minutes_from_now: int = 0, remind_at: str = "") -> str:
    """Schedule a reminder. Use minutes_from_now (e.g. 15) OR remind_at ('YYYY-MM-DD HH:MM' or 'HH:MM')."""
    if not message.strip():
        return "Please tell me what the reminder should say."

    target = _parse_reminder_time(int(minutes_from_now), remind_at)
    if target is None:
        return "Please specify when to remind you, either in minutes from now or a clock time."

    if target <= datetime.now():
        return "That reminder time is already in the past."

    iso_str = target.strftime("%Y-%m-%d %H:%M:%S")
    rem_id = create_reminder(message, iso_str)
    spoken_time = target.strftime("%I:%M %p on %B %d").lstrip("0")
    return f"Reminder {rem_id} set for {spoken_time}: {message.strip()}."


def list_reminders() -> str:
    """List all upcoming, unnotified reminders."""
    reminders = get_pending_reminders()
    if not reminders:
        return "You have no upcoming reminders."
    items = []
    for r in reminders[:5]:
        dt = datetime.strptime(r["remind_at"], "%Y-%m-%d %H:%M:%S")
        when = dt.strftime("%I:%M %p on %b %d").lstrip("0")
        items.append(f"Reminder {r['id']} at {when}: {r['message']}")
    return ". ".join(items) + "."


def delete_reminder(reminder_id: int) -> str:
    """Cancel an upcoming reminder by its numeric ID."""
    if remove_reminder(int(reminder_id)):
        return f"Cancelled reminder {reminder_id}."
    return f"Could not find reminder {reminder_id}."


# --- Live Weather Tool (Open-Meteo, no API key needed) ---

def get_weather(city: str = "") -> str:
    """Get live current weather and today's high and low temperature for a city."""
    target_city = (
        city.strip()
        or DEFAULT_CITY
        or get_fact("home_city")
        or get_fact("city")
        or ""
    )
    if not target_city:
        return "Which city would you like the weather for? You can also tell me to remember your home city."

    try:
        geo_resp = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": target_city, "count": 1, "language": "en", "format": "json"},
            timeout=8,
        )
        geo_resp.raise_for_status()
        results = geo_resp.json().get("results")
        if not results:
            return f"I couldn't find weather data for {target_city}."

        place = results[0]
        lat = place["latitude"]
        lon = place["longitude"]
        resolved_name = place.get("name", target_city)

        wx_resp = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
                "daily": "temperature_2m_max,temperature_2m_min",
                "timezone": "auto",
                "forecast_days": 1,
            },
            timeout=8,
        )
        wx_resp.raise_for_status()
        data = wx_resp.json()

        current = data["current"]
        daily = data["daily"]
        temp = round(current["temperature_2m"])
        feels = round(current["apparent_temperature"])
        humidity = round(current["relative_humidity_2m"])
        wind = round(current["wind_speed_10m"])
        condition = _WEATHER_CODES.get(int(current["weather_code"]), "mixed conditions")
        high = round(daily["temperature_2m_max"][0])
        low = round(daily["temperature_2m_min"][0])

        return (
            f"In {resolved_name}, it is currently {temp} degrees Celsius with {condition}, "
            f"feels like {feels}, humidity {humidity} percent, and wind {wind} kilometers per hour. "
            f"Today's high is {high} and low is {low} degrees."
        )
    except requests.RequestException as e:
        return f"I couldn't reach the weather service right now: {e}"


if __name__ == "__main__":
    print("--- Testing productivity.py ---")
    print(remember_fact("test_key", "jarvis_day6"))
    print(list_memories())
    print(forget_fact("test_key"))

    print(add_note("Day 6 Test", "SQLite notes are working."))
    print(get_notes("Day 6"))

    print(set_reminder("Stretch break", minutes_from_now=10))
    print(list_reminders())

    print(get_weather("Imphal"))