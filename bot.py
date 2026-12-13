"""Telegram Bot integration for ALADDIN'S JINN v12.0 (Real Production Mode)."""
import logging
from telegram import Update
from telegram.ext import Application, ApplicationBuilder, CommandHandler, ContextTypes

from config import TELEGRAM_BOT_TOKEN
from engine import build_dashboard_payload

logger = logging.getLogger(__name__)


def _format_market_summary(market_filter: str = "") -> str:
    data = build_dashboard_payload()
    if data["raw_ledger_count"] == 0:
        return (
            "🧞‍♂️ *ALADDIN'S JINN v12.0*\n"
            "No real historical records ingested yet. Open the web dashboard and click `+ INGEST REAL DATA` to add records."
        )

    lines = [
        f"🧞‍♂️ *ALADDIN'S JINN v12.0 — {data['ist_day']} ({data['ist_time']} IST)*",
        f"🔥 *Hot Cluster:* `{', '.join(data['hot_jodi_cluster'])}`",
        f"❄️ *Cold Matrix:* `{', '.join(data['cold_dormant_matrix'])}`",
        "",
    ]
    for m in data["markets"]:
        if market_filter and market_filter.lower() not in m["market"].lower():
            continue
        lines.append(f"📊 *{m['market']}* _(Quality: {m['quality']['grade']} · {m['quality']['completeness_pct']}%)_")
        if not m["signals"]:
            lines.append("  _No records ingested yet_")
        for s in m["signals"]:
            lines.append(
                f"  `{s['priority']}` Jodi *{s['jodi']}* | Panna `{s['panna']}` | Matro `{s['matro_panna']}` | Score *{s['consensus_score']}*"
            )
        lines.append("")
    lines.append("_Note: Historical statistical research only. No future guarantees._")
    return "\n".join(lines)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user.first_name if update.effective_user else "Operator"
    msg = (
        f"🧞‍♂️ *Welcome {user} to ALADDIN'S JINN v12.0!*\n\n"
        "Available Commands:\n"
        "• `/scan` — Live Market Matrix summary\n"
        "• `/kalyan` — Kalyan isolated signals\n"
        "• `/milan` — Milan Day & Night signals\n"
        "• `/rajdhani` — Rajdhani Day & Night signals\n"
        "• `/mainbazar` — Main Bazar signals\n"
        "• `/audit` — Data completeness & walk-forward report"
    )
    await update.message.reply_text(msg, parse_mode="Markdown")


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


async def cmd_audit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    data = build_dashboard_payload()
    lines = ["🛡️ *ALADDIN'S JINN — DATA INTEGRITY & WALK-FORWARD AUDIT*", ""]
    for m in data["markets"]:
        q = m["quality"]
        wf = m["walk_forward"]
        lines.append(
            f"• *{m['market']}*: {q['records']} draws | Completeness `{q['completeness_pct']}%` (Grade `{q['grade']}`) | "
            f"Walk-Forward Top-3 `{wf['hit_rate_pct']}%`"
        )
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


def create_telegram_app() -> Application | None:
    if not TELEGRAM_BOT_TOKEN:
        logger.info("TELEGRAM_BOT_TOKEN not set; running web dashboard in standalone mode.")
        return None
    tg_app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()
    tg_app.add_handler(CommandHandler("start", cmd_start))
    tg_app.add_handler(CommandHandler("scan", cmd_scan))
    tg_app.add_handler(CommandHandler("kalyan", cmd_kalyan))
    tg_app.add_handler(CommandHandler("milan", cmd_milan))
    tg_app.add_handler(CommandHandler("rajdhani", cmd_rajdhani))
    tg_app.add_handler(CommandHandler("mainbazar", cmd_mainbazar))
    tg_app.add_handler(CommandHandler("audit", cmd_audit))
    return tg_app
