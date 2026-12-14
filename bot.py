"""Telegram Bot integration for TAAZA KHABAR v17.0."""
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
        j_str = ", ".join(f"{x['value']}{'✅' if x.get('passed') else ''}" for x in m["top_jodis"])
        op_str = ", ".join(f"{x['value']}{'✅' if x.get('passed') else ''}" for x in m["open_panas"])
        cp_str = ", ".join(f"{x['value']}{'✅' if x.get('passed') else ''}" for x in m["close_panas"])
        mp_str = ", ".join(f"{x['value']}{'✅' if x.get('passed') else ''}" for x in m["top_matro_panas"])
        lines.append(f"📊 *{m['market']}* (`{m['latest_result']}`)")
        lines.append(f"  • Top Jodis ({len(m['top_jodis'])}): `{j_str}`")
        lines.append(f"  • Open Panas ({len(m['open_panas'])}): `{op_str}`")
        lines.append(f"  • Close Panas ({len(m['close_panas'])}): `{cp_str}`")
        lines.append(f"  • Matro Panas ({len(m['top_matro_panas'])}): `{mp_str}`")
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
