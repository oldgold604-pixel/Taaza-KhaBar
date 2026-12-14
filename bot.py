"""Telegram Bot integration for TAAZA KHABAR v18.0."""
import logging
from telegram import Update
from telegram.ext import Application, ApplicationBuilder, CommandHandler, ContextTypes

from config import TELEGRAM_BOT_TOKEN
from engine import build_dashboard_payload, sync_live_results_via_serper

logger = logging.getLogger(__name__)


def _format_market_summary(market_filter: str = "") -> str:
    data = build_dashboard_payload()
    lines = [f"🔥 *TAAZA KHABAR — {data['today_date_display']} ({data['ist_day']})*", ""]
    for m in data["markets"]:
        if market_filter and market_filter.lower() not in m["market"].lower():
            continue
        lines.append(f"📊 *{m['market']}* (`{m['latest_result']}`)")
        for p in m["jodi_pana_pairs"]:
            j_mark = "✅" if p.get("jodi_passed") else ""
            op_mark = "✅" if p.get("open_pana_passed") else ""
            cp_mark = "✅" if p.get("close_pana_passed") else ""
            lines.append(f"  • Jodi *{p['jodi']}*{j_mark} → Open `{p['open_pana']}`{op_mark} | Close `{p['close_pana']}`{cp_mark}")
        lines.append("")
    return "\n".join(lines)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(_format_market_summary(), parse_mode="Markdown")


async def cmd_scan(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await sync_live_results_via_serper()
    await update.message.reply_text(_format_market_summary(), parse_mode="Markdown")


async def cmd_pass(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    data = build_dashboard_payload()
    if not data["pass_history"]:
        await update.message.reply_text("✅ *No live PASS hits recorded yet.*", parse_mode="Markdown")
        return
    lines = ["✅ *TAAZA KHABAR — VERIFIED LIVE PASS LEDGER*", ""]
    for ev in data["pass_history"][:15]:
        lines.append(f"• *{ev['date_display']}* | *{ev['market']}* (`{ev['result']}`) → {', '.join(ev['passed_tags'])}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


def create_telegram_app() -> Application | None:
    if not TELEGRAM_BOT_TOKEN:
        return None
    tg_app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()
    tg_app.add_handler(CommandHandler("start", cmd_start))
    tg_app.add_handler(CommandHandler("scan", cmd_scan))
    tg_app.add_handler(CommandHandler("pass", cmd_pass))
    return tg_app
