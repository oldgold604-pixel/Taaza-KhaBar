"""Configuration settings for TAAZA KHABAR v19.0 (Panel Chart Math: Cut/Total/Diff/Pana-Family)."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("DB_PATH", str(BASE_DIR / "taaza_khabar_v19.sqlite3")))

IST = ZoneInfo("Asia/Kolkata")
TIMEZONE_NAME = "Asia/Kolkata"
CYCLE_RESET_HOUR_IST = 6  # Locked daily cycle from 06:00 AM IST until next 06:00 AM IST

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "https://taaza-khabar-2.onrender.com/webhook").strip()

SERPER_API_KEY = os.getenv("SERPER_API_KEY", "00569f59359471312d46b3ed06518ffe95202641").strip()
AUTO_FEED_URL = os.getenv("AUTO_FEED_URL", "").strip()
AUTO_FEED_DEFAULT_MARKET = os.getenv("AUTO_FEED_DEFAULT_MARKET", "").strip()
AUTO_SYNC_INTERVAL_MIN = max(5, int(os.getenv("AUTO_SYNC_INTERVAL_MIN", "15")))

MARKETS = [
    {"name": "Sri Devi", "time": "11:35 AM - 12:35 PM", "schedule_days": 7},
    {"name": "Time Bazar", "time": "01:00 PM - 02:00 PM", "schedule_days": 6},
    {"name": "Milan Day", "time": "03:00 PM - 05:00 PM", "schedule_days": 6},
    {"name": "Rajdhani Day", "time": "03:10 PM - 05:10 PM", "schedule_days": 6},
    {"name": "Kalyan", "time": "03:45 PM - 05:45 PM", "schedule_days": 6},
    {"name": "Milan Night", "time": "09:00 PM - 11:00 PM", "schedule_days": 6},
    {"name": "Rajdhani Night", "time": "09:30 PM - 11:45 PM", "schedule_days": 6},
    {"name": "Main Bazar", "time": "09:40 PM - 12:05 AM", "schedule_days": 6},
]
