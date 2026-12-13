
"""Telegram Bot integration for TAAZA KHABAR v13.0."""
import logging
from telegram import Update
from telegram.ext import Application, ApplicationBuilder, CommandHandler, ContextTypes

from config import TELEGRAM_BOT_TOKEN
from engine import build_dashboard_payload

logger = logging.getLogger(__name__)


def _format_market_summary(market_filter: str = "") -> str:
    data = build_dashboard_payload()
    lines = [f"🔥 *TAAZA KHABAR — {data['ist_day']} ({data['ist_time']} IST)*", ""]
    for m in data["markets"]:
        if market_filter and market_filter.lower() not in m["market"].lower():
            continue
        j_str = ", ".join(x["value"] for x in m["top_jodis"])
        p_str = ", ".join(x["value"] for x in m["top_panas"])
        mp_str = ", ".join(x["value"] for x in m["top_matro_panas"])
        lines.append(f"📊 *{m['market']}* (`{m['latest_result']}`)")
        lines.append(f"  • Top Jodis ({len(m['top_jodis'])}): `{j_str}`")
        lines.append(f"  • Top Panas ({len(m['top_panas'])}): `{p_str}`")
        lines.append(f"  • Matro Panas ({len(m['top_matro_panas'])}): `{mp_str}`")
        lines.append("")
    return "\n".join(lines)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(_format_market_summary(), parse_mode="Markdown")


async def cmd_scan(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(_format_market_summary(), parse_mode="Markdown")


async def cmd_kalyan(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(_format_market_summary("Kalyan"), parse_mode="Markdown")


async def cmd_milan(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(_format_market_summary("Milan"), parse_mode="Markdown")


async def cmd_rajdhani(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(_format_market_summary("Rajdhani"), parse_mode="Markdown")


async def cmd_mainbazar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(_format_market_summary("Main Bazar"), parse_mode="Markdown")


def create_telegram_app() -> Application | None:
    if not TELEGRAM_BOT_TOKEN:
        return None
    tg_app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()
    tg_app.add_handler(CommandHandler("start", cmd_start))
    tg_app.add_handler(CommandHandler("scan", cmd_scan))
    tg_app.add_handler(CommandHandler("kalyan", cmd_kalyan))
    tg_app.add_handler(CommandHandler("milan", cmd_milan))
    tg_app.add_handler(CommandHandler("rajdhani", cmd_rajdhani))
    tg_app.add_handler(CommandHandler("mainbazar", cmd_mainbazar))
    return tg_app
