"""Configuration settings for TAAZA KHABAR v21.0 (8 Exact Day/Night Markets + Strict Day/Night Isolation)."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("DB_PATH", str(BASE_DIR / "taaza_khabar_v21.sqlite3")))

IST = ZoneInfo("Asia/Kolkata")
TIMEZONE_NAME = "Asia/Kolkata"
CYCLE_RESET_HOUR_IST = 6  # Locked daily cycle from 06:00 AM IST until next 06:00 AM IST

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "https://taaza-khabar-3.onrender.com/webhook").strip()

SERPER_API_KEY = os.getenv("SERPER_API_KEY", "00569f59359471312d46b3ed06518ffe95202641").strip()
AUTO_FEED_URL = os.getenv("AUTO_FEED_URL", "").strip()
AUTO_FEED_DEFAULT_MARKET = os.getenv("AUTO_FEED_DEFAULT_MARKET", "").strip()
AUTO_SYNC_INTERVAL_MIN = max(5, int(os.getenv("AUTO_SYNC_INTERVAL_MIN", "15")))

MARKETS = [
    {"name": "Sri Devi Day", "time": "11:35 AM - 12:35 PM", "schedule_days": 7, "session": "day"},
    {"name": "Time Bazar Day", "time": "01:00 PM - 02:00 PM", "schedule_days": 6, "session": "day"},
    {"name": "Milan Day", "time": "03:00 PM - 05:00 PM", "schedule_days": 6, "session": "day"},
    {"name": "Kalyan Day", "time": "03:45 PM - 05:45 PM", "schedule_days": 6, "session": "day"},
    {"name": "Sri Devi Night", "time": "07:00 PM - 08:00 PM", "schedule_days": 7, "session": "night"},
    {"name": "Time Bazar Night", "time": "08:30 PM - 10:30 PM", "schedule_days": 6, "session": "night"},
    {"name": "Milan Night", "time": "09:00 PM - 11:00 PM", "schedule_days": 6, "session": "night"},
    {"name": "Kalyan Night", "time": "09:25 PM - 11:30 PM", "schedule_days": 6, "session": "night"},
]
