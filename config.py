import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "memory" / "jarvis.db"

# Optional fallback city for weather (you can also set DEFAULT_CITY in .env
# or tell Jarvis "remember my city is ...")
DEFAULT_CITY = os.getenv("DEFAULT_CITY", "").strip()

# Gemini AI settings
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = "gemini-2.5-flash"
MAX_HISTORY_TURNS = 10  # Remembers the last 10 user/assistant exchanges

SYSTEM_PROMPT = (
    "You are Jarvis, a sharp, helpful personal desktop voice assistant running "
    "locally on the user's Windows laptop. "
    "You have real tools to control volume, mute, screen brightness, system stats, "
    "screenshots, screen lock, power actions, apps, websites, web searches, "
    "long-term memory facts, notes, timed reminders, and live weather. "
    "Whenever the user asks you to remember something about them, call remember_fact. "
    "Whenever the user asks for an action, note, reminder, or weather, call the "
    "appropriate tool—never pretend you completed an action without calling it. "
    "Keep spoken replies concise (1 to 3 short sentences) in plain English only: "
    "never use markdown, bullet points, asterisks, hashtags, emojis, or code blocks."
)

# Voice settings ("en-GB-RyanNeural" gives a classic British Jarvis voice)
TTS_VOICE = "en-GB-RyanNeural"
TTS_RATE = "+5%"

# Wake-word settings (offline via openWakeWord)
WAKE_WORD_MODEL = "hey_jarvis"
WAKE_WORD_THRESHOLD = 0.5

# Microphone settings
LISTEN_TIMEOUT = 5      # Max seconds to wait for you to start speaking
PHRASE_TIME_LIMIT = 10  # Max seconds for a single spoken command