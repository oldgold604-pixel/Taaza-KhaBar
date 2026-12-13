"""ALADDIN'S JINN v12.0 — Real Production FastAPI Web Dashboard + SQLite WAL."""
import csv
import io
import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from telegram import Update

from bot import create_telegram_app
from config import BASE_DIR, WEBHOOK_URL
from engine import (
    build_dashboard_payload,
    clear_all_records,
    ingest_feed_payload,
    init_db,
    parse_and_save_chart_text,
    save_draw,
)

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


class ChartPasteIn(BaseModel):
    market: str = Field(min_length=2, max_length=80)
    raw_text: str = Field(min_length=4, max_length=250000)


class FeedSyncIn(BaseModel):
    feed_url: str = Field(min_length=8, max_length=1000)
    default_market: str = Field(default="", max_length=80)


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
def dashboard():
    return (BASE_DIR / "static" / "index.html").read_text(encoding="utf-8")


@app.get("/api/health")
def health():
    return {"status": "ONLINE", "version": "12.0.0", "mode": "real_production"}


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
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
            resp = await client.get(item.feed_url, headers={"Accept": "application/json,text/csv,*/*"})
        if resp.status_code >= 300:
            raise HTTPException(status_code=400, detail=f"Feed returned HTTP {resp.status_code}")
        return ingest_feed_payload(resp.text, default_market=item.default_market)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Feed sync error: {exc}")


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


@app.post("/api/clear")
def reset_database():
    deleted = clear_all_records()
    return {"cleared": True, "deleted_rows": deleted}


@app.get("/api/report.md")
def export_markdown():
    data = build_dashboard_payload(scan_offset=SCAN_COUNTER["offset"])
    lines = [
        "# ALADDIN'S JINN v12.0 — Real Historical Audit & Market Report",
        f"- **Generated (IST):** {data['ist_day']} {data['ist_time']}",
        f"- **Total Real Records Stored:** {data['raw_ledger_count']}",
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
        headers={"Content-Disposition": 'attachment; filename="aladdin_jinn_real_report.md"'},
    )


@app.post("/webhook")
async def telegram_webhook(request: Request):
    if not tg_app:
        return {"ok": False, "detail": "Telegram bot token not configured."}
    payload = await request.json()
    update = Update.de_json(payload, tg_app.bot)
    await tg_app.process_update(update)
    return {"ok": True}
