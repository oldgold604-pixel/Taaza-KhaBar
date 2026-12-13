"""TAAZA KHABAR v13.0 — Zero-Manual FastAPI Server + Background Auto-Sync + Smokey Jinn UI."""
import asyncio
import csv
import io
import logging
from contextlib import asynccontextmanager, suppress

import httpx
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from telegram import Update

from bot import create_telegram_app
from config import (
    AUTO_FEED_DEFAULT_MARKET,
    AUTO_FEED_URL,
    AUTO_SYNC_INTERVAL_MIN,
    BASE_DIR,
    WEBHOOK_URL,
)
from engine import (
    build_dashboard_payload,
    ingest_feed_payload,
    init_db,
    parse_and_save_chart_text,
    save_draw,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("taaza_khabar")

tg_app = create_telegram_app()
SCAN_COUNTER = {"offset": 0}


async def _run_feed_sync(feed_url: str, default_market: str = "") -> dict:
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
        resp = await client.get(feed_url, headers={"Accept": "application/json,text/csv,*/*"})
    if resp.status_code >= 300:
        raise ValueError(f"Feed returned HTTP {resp.status_code}")
    return ingest_feed_payload(resp.text, default_market=default_market)


async def _background_auto_sync_loop():
    while True:
        if AUTO_FEED_URL:
            try:
                await _run_feed_sync(AUTO_FEED_URL, AUTO_FEED_DEFAULT_MARKET)
            except Exception as exc:
                logger.warning("Auto-sync skipped: %s", exc)
        await asyncio.sleep(AUTO_SYNC_INTERVAL_MIN * 60)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    bg_task = asyncio.create_task(_background_auto_sync_loop())
    if tg_app:
        await tg_app.initialize()
        await tg_app.start()
        if WEBHOOK_URL:
            try:
                await tg_app.bot.set_webhook(url=WEBHOOK_URL)
            except Exception as exc:
                logger.warning("Webhook registration skipped: %s", exc)
    yield
    bg_task.cancel()
    with suppress(asyncio.CancelledError):
        await bg_task
    if tg_app:
        await tg_app.stop()
        await tg_app.shutdown()


app = FastAPI(title="TAAZA KHABAR v13.0", version="13.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


class DrawIn(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    platform: str = Field(min_length=2, max_length=80)
    open_pana: str = Field(pattern=r"^\d{3}$")
    close_pana: str = Field(pattern=r"^\d{3}$")


class ChartPasteIn(BaseModel):
    market: str = Field(min_length=2, max_length=80)
    raw_text: str = Field(min_length=4, max_length=250000)


class FeedSyncIn(BaseModel):
    feed_url: str = Field(min_length=8, max_length=1000)
    default_market: str = Field(default="", max_length=80)


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
def dashboard():
    return (BASE_DIR / "static" / "index.html").read_text(encoding="utf-8")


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


@app.post("/api/parse-chart")
def parse_chart(item: ChartPasteIn):
    try:
        return parse_and_save_chart_text(item.raw_text, item.market, source="chart_paste")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@app.post("/api/sync-feed")
async def sync_feed(item: FeedSyncIn):
    if not item.feed_url.startswith(("http://", "https://")):
        raise HTTPException(status_code=422, detail="Feed URL must start with http:// or https://")
    try:
        return await _run_feed_sync(item.feed_url, default_market=item.default_market)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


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
        "# TAAZA KHABAR — Market-Isolated Statistical Report",
        f"- **Generated (IST):** {data['ist_day']} {data['ist_time']}",
        f"- **Total Records:** {data['raw_ledger_count']}",
        "",
    ]
    for m in data["markets"]:
        q = m["quality"]
        lines.append(f"## {m['market']} (Latest: {m['latest_result']} · Grade {q['grade']})")
        lines.append(f"- **Top Jodis ({len(m['top_jodis'])}):** {', '.join(x['value'] for x in m['top_jodis'])}")
        lines.append(f"- **Top Panas ({len(m['top_panas'])}):** {', '.join(x['value'] for x in m['top_panas'])}")
        lines.append(f"- **Top Matro Panas ({len(m['top_matro_panas'])}):** {', '.join(x['value'] for x in m['top_matro_panas'])}")
        lines.append("")
    return Response(
        content="\n".join(lines),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="taaza_khabar_signals.md"'},
    )


@app.post("/webhook")
async def telegram_webhook(request: Request):
    if not tg_app:
        return {"ok": False, "detail": "Telegram bot token not configured."}
    payload = await request.json()
    update = Update.de_json(payload, tg_app.bot)
    await tg_app.process_update(update)
    return {"ok": True}
