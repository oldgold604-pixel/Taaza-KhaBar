"""ALADDIN'S JINN v12.0 — FastAPI Web Dashboard + SQLite WAL + Telegram Webhook."""
import csv
import io
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from telegram import Update

from bot import create_telegram_app
from config import BASE_DIR, WEBHOOK_URL
from engine import build_dashboard_payload, init_db, save_draw

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("aladdin_jinn")

tg_app = create_telegram_app()
SCAN_COUNTER = {"offset": 0}


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    if tg_app:
        await tg_app.initialize()
        await tg_app.start()
        if WEBHOOK_URL:
            try:
                await tg_app.bot.set_webhook(url=WEBHOOK_URL)
                logger.info("Telegram webhook registered at %s", WEBHOOK_URL)
            except Exception as exc:
                logger.warning("Webhook registration skipped: %s", exc)
    yield
    if tg_app:
        await tg_app.stop()
        await tg_app.shutdown()


app = FastAPI(title="ALADDIN'S JINN v12.0", version="12.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


class DrawIn(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    platform: str = Field(min_length=2, max_length=80)
    open_pana: str = Field(pattern=r"^\d{3}$")
    close_pana: str = Field(pattern=r"^\d{3}$")


@app.get("/", response_class=HTMLResponse)
def dashboard():
    return (BASE_DIR / "static" / "index.html").read_text(encoding="utf-8")


@app.get("/api/health")
def health():
    return {
        "status": "ONLINE & HARVESTING",
        "version": "12.0.0",
        "telegram_bot_active": tg_app is not None,
    }


@app.get("/api/dashboard")
def get_dashboard(scan: int = 0):
    if scan:
        SCAN_COUNTER["offset"] += 1
    return build_dashboard_payload(scan_offset=SCAN_COUNTER["offset"])


@app.post("/api/results")
def add_draw(item: DrawIn):
    try:
        saved = save_draw(item.date, item.platform, item.open_pana, item.close_pana, source="manual")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"saved": True, **saved}


@app.post("/api/import/csv")
async def import_csv(file: UploadFile = File(...)):
    raw = (await file.read()).decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(raw))
    inserted, skipped = 0, 0
    for row in reader:
        try:
            save_draw(
                date=row["date"],
                platform=row["platform"],
                open_pana=row["open_pana"],
                close_pana=row["close_pana"],
                source="csv",
            )
            inserted += 1
        except Exception:
            skipped += 1
    return {"inserted": inserted, "skipped": skipped}


@app.get("/api/report.md")
def export_markdown():
    data = build_dashboard_payload(scan_offset=SCAN_COUNTER["offset"])
    lines = [
        f"# ALADDIN'S JINN v12.0 — Market-Isolated Consensus & Quality Report",
        f"- **Generated (IST):** {data['ist_day']} {data['ist_time']}",
        f"- **Hot Jodi Cluster:** {', '.join(data['hot_jodi_cluster'])}",
        f"- **Cold Dormant Matrix:** {', '.join(data['cold_dormant_matrix'])}",
        "",
    ]
    for m in data["markets"]:
        q = m["quality"]
        wf = m["walk_forward"]
        lines.append(f"## {m['market']} ({m['mode']})")
        lines.append(f"- Data Quality: Grade **{q['grade']}** ({q['completeness_pct']}% complete, {q['missing_days']} missing days)")
        lines.append(f"- Out-of-Sample Walk-Forward Top-3 Hit Rate: **{wf['hit_rate_pct']}%** (Random baseline: {wf['baseline_pct']}%)")
        for s in m["signals"]:
            lines.append(f"  - `{s['priority']}` Jodi **{s['jodi']}** | Panna `{s['panna']}` | Matro `{s['matro_panna']}` | Score `{s['consensus_score']}`")
        lines.append("")
    return Response(
        content="\n".join(lines),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="aladdin_jinn_v12_report.md"'},
    )

@app.api_route("/", methods=["GET", "HEAD"],
@app.post("/webhook")
async def telegram_webhook(request: Request):
    if not tg_app:
        return {"ok": False, "detail": "Telegram bot token not configured."}
    payload = await request.json()
    update = Update.de_json(payload, tg_app.bot)
    await tg_app.process_update(update)
    return {"ok": True}
