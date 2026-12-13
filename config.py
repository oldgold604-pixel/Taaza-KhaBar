"""Configuration settings for ALADDIN'S JINN v12.0 (Render + FastAPI + Telegram Bot)."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("DB_PATH", str(BASE_DIR / "aladdin_jinn.sqlite3")))

IST = ZoneInfo("Asia/Kolkata")
TIMEZONE_NAME = "Asia/Kolkata"

# IMPORTANT: Revoke any previously committed token in @BotFather and set TELEGRAM_BOT_TOKEN in Render Environment Variables.
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "https://alaadinkajinn.onrender.com/webhook").strip()

MARKETS = [
    {"name": "Kalyan", "mode": "High Consensus Filter (2-3 Precision Signals)", "max_rows": 3, "schedule_days": 6},
    {"name": "Milan Day", "mode": "High Consensus Filter (2-3 Precision Signals)", "max_rows": 2, "schedule_days": 6},
    {"name": "Milan Night", "mode": "High Consensus Filter (2-3 Precision Signals)", "max_rows": 2, "schedule_days": 6},
    {"name": "Rajdhani Day", "mode": "High Consensus Filter (2-3 Precision Signals)", "max_rows": 3, "schedule_days": 6},
    {"name": "Rajdhani Night", "mode": "Broad Variance Matrix (7-8 Candidates)", "max_rows": 6, "schedule_days": 6},
    {"name": "Main Bazar", "mode": "High Consensus Filter (2-3 Precision Signals)", "max_rows": 3, "schedule_days": 6},
]
