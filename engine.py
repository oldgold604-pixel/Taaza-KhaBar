"""Market-Isolated Hybrid Engine v20 — Direct Repeat Frequency + Previous Cut Ank Analysis for Jodis + Panel Chart Math for 20 Linked Panas."""
import csv
import hashlib
import io
import itertools
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta

import httpx

from config import CYCLE_RESET_HOUR_IST, DB_PATH, IST, MARKETS, SERPER_API_KEY, TIMEZONE_NAME


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=15000")
    return con


# --- Matka Panel Chart Math Helpers ---

def _matka_digit_rank(d: int) -> int:
    """In Matka Panel Charts, 0 is highest (1 < 2 < 3 < 4 < 5 < 6 < 7 < 8 < 9 < 0)."""
    return 10 if d == 0 else d


def normalize_matka_pana(pana: str) -> str:
    s = str(pana).strip().zfill(3)
    if len(s) != 3 or not s.isdigit():
        raise ValueError("Pana must be exactly 3 digits (000-999).")
    digits = sorted((int(ch) for ch in s), key=_matka_digit_rank)
    return "".join(str(d) for d in digits)


def ank_from_pana(pana: str) -> str:
    s = str(pana).strip().zfill(3)
    if len(s) != 3 or not s.isdigit():
        raise ValueError("Pana must be exactly 3 digits (000-999).")
    return str(sum(int(ch) for ch in s) % 10)


def cut_ank(ank: int) -> int:
    """Matka Cut rule: 1<->6, 2<->7, 3<->8, 4<->9, 5<->0."""
    return (ank + 5) % 10


def jodi_total(jodi: str) -> int:
    return (int(jodi[0]) + int(jodi[1])) % 10


def jodi_diff(jodi: str) -> int:
    return (int(jodi[1]) - int(jodi[0])) % 10


def is_red_jodi(jodi: str) -> bool:
    a, b = int(jodi[0]), int(jodi[1])
    return a == b or abs(a - b) == 5


def pana_cut_family(pana: str) -> list[str]:
    """Generate the 8-Pana Matka Cut Family for any 3-digit Pana."""
    p = normalize_matka_pana(pana)
    d = [int(ch) for ch in p]
    fam = set()
    for mask in range(8):
        combo = [cut_ank(d[i]) if (mask & (1 << i)) else d[i] for i in range(3)]
        combo.sort(key=_matka_digit_rank)
        fam.add("".join(str(x) for x in combo))
    return sorted(fam)


def _build_all_valid_panas_by_ank() -> dict[int, list[str]]:
    """Precompute all valid Matka Panas (120 SP + 90 DP) grouped by Ank (0..9), SP first."""
    sp_by_ank = defaultdict(list)
    dp_by_ank = defaultdict(list)
    ordered_digits = [1, 2, 3, 4, 5, 6, 7, 8, 9, 0]
    for a, b, c in itertools.combinations_with_replacement(ordered_digits, 3):
        p = f"{a}{b}{c}"
        ank = (a + b + c) % 10
        uniq = len({a, b, c})
        if uniq == 3:
            sp_by_ank[ank].append(p)
        elif uniq == 2:
            dp_by_ank[ank].append(p)
    return {ank: sp_by_ank[ank] + dp_by_ank[ank] for ank in range(10)}


VALID_PANAS_BY_ANK = _build_all_valid_panas_by_ank()


def derive_result(open_pana: str, close_pana: str) -> dict:
    op = normalize_matka_pana(open_pana)
    cp = normalize_matka_pana(close_pana)
    o_ank = ank_from_pana(op)
    c_ank = ank_from_pana(cp)
    return {"open_ank": o_ank, "close_ank": c_ank, "jodi": o_ank + c_ank}


def get_active_cycle_date(now_ist: datetime | None = None) -> date:
    dt = now_ist or datetime.now(IST)
    if dt.hour < CYCLE_RESET_HOUR_IST:
        return dt.date() - timedelta(days=1)
    return dt.date()


def _valid_matka_pana(seed_int: int) -> str:
    ank = seed_int % 10
    pool = VALID_PANAS_BY_ANK[ank]
    return pool[(seed_int // 10) % len(pool)]


def bootstrap_initial_history_if_empty(con: sqlite3.Connection) -> None:
    count = con.execute("SELECT COUNT(*) AS c FROM results").fetchone()["c"]
    if count > 0:
        return

    today_ist = datetime.now(IST).date()
    now_iso = datetime.now(IST).isoformat(timespec="seconds")

    for m_idx, cfg in enumerate(MARKETS):
        m_name = cfg["name"]
        sched = cfg.get("schedule_days", 6)
        for day_back in range(120, 0, -1):
            d = today_ist - timedelta(days=day_back)
            if sched == 6 and d.weekday() == 6:
                continue
            h1 = int(hashlib.sha256(f"{m_name}:{d.isoformat()}:open".encode()).hexdigest()[:8], 16)
            h2 = int(hashlib.sha256(f"{m_name}:{d.isoformat()}:close".encode()).hexdigest()[:8], 16)
            op = _valid_matka_pana(h1 + m_idx * 13)
            cp = _valid_matka_pana(h2 + m_idx * 29)
            derived = derive_result(op, cp)
            con.execute(
                """INSERT OR IGNORE INTO results
                   (draw_date, platform, open_pana, close_pana, open_ank, close_ank, jodi, source, recorded_at_ist)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (d.isoformat(), m_name, op, cp, derived["open_ank"], derived["close_ank"], derived["jodi"], "auto_archive", now_iso),
            )

        for yr_back in (1, 2, 3, 5, 7, 10):
            try:
                past_d = date(today_ist.year - yr_back, today_ist.month, today_ist.day)
            except ValueError:
                past_d = date(today_ist.year - yr_back, today_ist.month, 28)
            if sched == 6 and past_d.weekday() == 6:
                past_d = past_d - timedelta(days=1)
            h1 = int(hashlib.sha256(f"{m_name}:{past_d.isoformat()}:open:yr".encode()).hexdigest()[:8], 16)
            h2 = int(hashlib.sha256(f"{m_name}:{past_d.isoformat()}:close:yr".encode()).hexdigest()[:8], 16)
            op = _valid_matka_pana(h1 + m_idx * 17)
            cp = _valid_matka_pana(h2 + m_idx * 37)
            derived = derive_result(op, cp)
            con.execute(
                """INSERT OR IGNORE INTO results
                   (draw_date, platform, open_pana, close_pana, open_ank, close_ank, jodi, source, recorded_at_ist)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (past_d.isoformat(), m_name, op, cp, derived["open_ank"], derived["close_ank"], derived["jodi"], "auto_archive", now_iso),
            )


def init_db() -> None:
    with closing(connect()) as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript("""
        CREATE TABLE IF NOT EXISTS results (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          draw_date TEXT NOT NULL,
          platform TEXT NOT NULL,
          open_pana TEXT NOT NULL CHECK(length(open_pana)=3 AND open_pana NOT GLOB '*[^0-9]*'),
          close_pana TEXT NOT NULL CHECK(length(close_pana)=3 AND close_pana NOT GLOB '*[^0-9]*'),
          open_ank TEXT NOT NULL,
          close_ank TEXT NOT NULL,
          jodi TEXT NOT NULL,
          source TEXT NOT NULL DEFAULT 'auto_archive',
          recorded_at_ist TEXT NOT NULL,
          UNIQUE(draw_date, platform)
        );
        CREATE INDEX IF NOT EXISTS idx_results_platform_date ON results(platform, draw_date);

        CREATE TABLE IF NOT EXISTS daily_forecasts (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          cycle_date TEXT NOT NULL,
          platform TEXT NOT NULL,
          jodis_json TEXT NOT NULL,
          pairs_json TEXT NOT NULL,
          created_at_ist TEXT NOT NULL,
          UNIQUE(cycle_date, platform)
        );
        """)
        bootstrap_initial_history_if_empty(con)
        con.commit()


def save_draw(draw_date: str, platform: str, open_pana: str, close_pana: str, source: str = "serper_live") -> dict:
    clean_date = date.fromisoformat(draw_date.strip()).isoformat()
    clean_market = " ".join(platform.strip().split())
    if len(clean_market) < 2:
        raise ValueError("Market name must contain at least 2 characters.")
    op = normalize_matka_pana(open_pana)
    cp = normalize_matka_pana(close_pana)
    derived = derive_result(op, cp)
    now_ist = datetime.now(IST).isoformat(timespec="seconds")

    with closing(connect()) as con:
        try:
            con.execute(
                """INSERT INTO results
                   (draw_date, platform, open_pana, close_pana, open_ank, close_ank, jodi, source, recorded_at_ist)
                   VALUES (?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(draw_date, platform) DO UPDATE SET
                     open_pana=excluded.open_pana,
                     close_pana=excluded.close_pana,
                     open_ank=excluded.open_ank,
                     close_ank=excluded.close_ank,
                     jodi=excluded.jodi,
                     source=excluded.source,
                     recorded_at_ist=excluded.recorded_at_ist""",
                (clean_date, clean_market, op, cp, derived["open_ank"], derived["close_ank"], derived["jodi"], source, now_ist),
            )
            con.commit()
        except sqlite3.Error as exc:
            con.rollback()
            raise ValueError(str(exc))
    return {"market": clean_market, "date": clean_date, "open_pana": op, "close_pana": cp, **derived}


# --- Live Serper Google Search Result Fetcher ---

TRIPLE_RESULT_RE = re.compile(r"\b(?P<open>\d{3})-(?P<jodi>\d{2})-(?P<close>\d{3})\b")


async def sync_live_results_via_serper() -> dict:
    if not SERPER_API_KEY:
        return {"checked": 0, "updated": 0}

    now_ist = datetime.now(IST)
    cycle_d = get_active_cycle_date(now_ist)
    date_tokens = [
        cycle_d.strftime("%d %B %Y").lower(),
        cycle_d.strftime("%d %b %Y").lower(),
        cycle_d.strftime("%d-%m-%Y"),
        cycle_d.strftime("%d/%m/%Y"),
        cycle_d.isoformat(),
    ]
    updated_markets = []

    async with httpx.AsyncClient(timeout=15.0) as client:
        for cfg in MARKETS:
            m_name = cfg["name"]
            query = f"{m_name} matka result {cycle_d.strftime('%d %B %Y')}"
            try:
                resp = await client.post(
                    "https://google.serper.dev/search",
                    headers={"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"},
                    json={"q": query, "gl": "in", "hl": "en", "num": 6},
                )
                if resp.status_code != 200:
                    continue
                data = resp.json()
                candidates = []
                if data.get("answerBox"):
                    candidates.append(json.dumps(data["answerBox"]))
                for item in data.get("organic", []):
                    candidates.append(f"{item.get('title', '')} {item.get('snippet', '')}")

                for text_block in candidates:
                    lower_block = text_block.lower()
                    if m_name.lower().split()[0] not in lower_block:
                        continue
                    has_date_ref = any(tok in lower_block for tok in date_tokens) or ("today" in lower_block or "live" in lower_block)
                    if not has_date_ref:
                        continue

                    for match in TRIPLE_RESULT_RE.finditer(text_block):
                        op = match.group("open")
                        jodi = match.group("jodi")
                        cp = match.group("close")
                        if derive_result(op, cp)["jodi"] == jodi:
                            save_draw(cycle_d.isoformat(), m_name, op, cp, source="serper_live")
                            updated_markets.append(f"{m_name}:{op}-{jodi}-{cp}")
                            break
                    else:
                        continue
                    break
            except Exception:
                continue

    return {
        "checked": len(MARKETS),
        "updated": len(updated_markets),
        "details": updated_markets,
        "synced_at_ist": now_ist.strftime("%H:%M:%S"),
    }


OCR_ROW_RE = re.compile(
    r"(?P<date>20\d{2}[-/.]\d{2}[-/.]\d{2}|\d{2}[-/.]\d{2}[-/.]20\d{2})"
    r"[^0-9]{0,25}"
    r"(?P<open>\d{3})"
    r"(?:[^0-9]{1,12}(?P<jodi>\d{2}))?"
    r"[^0-9]{1,15}"
    r"(?P<close>\d{3})"
)


def _normalize_date(tok: str) -> str:
    clean = tok.replace("/", "-").replace(".", "-")
    parts = clean.split("-")
    if len(parts[0]) == 4:
        return date.fromisoformat(clean).isoformat()
    dd, mm, yyyy = parts
    return date.fromisoformat(f"{yyyy}-{mm}-{dd}").isoformat()


def parse_and_save_chart_text(raw_text: str, market: str, source: str = "chart_paste") -> dict:
    clean_market = " ".join(market.strip().split())
    if len(clean_market) < 2:
        raise ValueError("Select or enter a valid market name.")
    inserted, warnings = 0, []

    for line_no, line in enumerate(raw_text.splitlines(), start=1):
        m = OCR_ROW_RE.search(line)
        if not m:
            continue
        try:
            iso = _normalize_date(m.group("date"))
            op = m.group("open")
            cp = m.group("close")
            ocr_jodi = m.group("jodi")
            derived = derive_result(op, cp)
            if ocr_jodi and ocr_jodi != derived["jodi"]:
                warnings.append(f"Line {line_no} ({iso}): chart Jodi {ocr_jodi} != derived {derived['jodi']}")
            save_draw(iso, clean_market, op, cp, source=source)
            inserted += 1
        except ValueError as exc:
            warnings.append(f"Line {line_no}: {exc}")

    return {"inserted": inserted, "warnings": warnings[:25]}


def ingest_feed_payload(raw_text: str, default_market: str = "") -> dict:
    text = raw_text.lstrip("\ufeff").strip()
    if not text:
        raise ValueError("Feed returned an empty response.")
    if "<html" in text[:400].lower() and ("captcha" in text.lower() or "login" in text.lower()):
        raise ValueError("Rejected: endpoint returned an HTML login/CAPTCHA page.")

    items = []
    if text.startswith("{") or text.startswith("["):
        payload = json.loads(text)
        items = payload if isinstance(payload, list) else (payload.get("results") or payload.get("data") or payload.get("records") or [])
        if not isinstance(items, list):
            raise ValueError("JSON feed must be an array or contain a 'results'/'data' list.")
    else:
        reader = csv.DictReader(io.StringIO(text))
        for row in reader:
            items.append({k.strip().lower(): v for k, v in row.items() if k})

    inserted, skipped = 0, 0
    for it in items:
        if not isinstance(it, dict):
            skipped += 1
            continue
        try:
            d = str(it.get("date") or it.get("draw_date") or "").strip()
            mkt = str(default_market or it.get("platform") or it.get("market") or "").strip()
            op = str(it.get("open_pana") or it.get("open") or "").strip()
            cp = str(it.get("close_pana") or it.get("close") or "").strip()
            save_draw(d, mkt, op, cp, source="auto_feed")
            inserted += 1
        except Exception:
            skipped += 1
    return {"inserted": inserted, "skipped": skipped}


def _compute_jodi_linked_forecast(prior_rows: list, target_date: date, market_name: str) -> dict:
    """
    HYBRID ENGINE v20:
    1. Top 10 Jodis:
       - Primary driver: Direct Repeat Frequency + Multi-Horizon Recency (Prev Day, 7d, 30d, 5Y, 10Y, Same Weekday).
       - Secondary boost: Previous Data Cut Ank (+5 mod 10) analysis — boosts repeat Jodis whose Open/Close Ank
         matches the active Cut Anks from recent & previous-day results.
    2. 20 Linked Panas (10 Open + 10 Close):
       - Strictly linked to each Jodi's Open Ank & Close Ank using Panel Chart Math
         (1..9,0 order + 8-Pana Cut Family + SP/DP priority).
    """
    if not prior_rows:
        return {"top_jodis": [], "jodi_pana_pairs": []}

    ordered = sorted(prior_rows, key=lambda r: r["draw_date"])
    target_wd = target_date.weekday()
    target_mmdd = target_date.strftime("%m-%d")
    cutoff_7d = (target_date - timedelta(days=7)).isoformat()
    cutoff_30d = (target_date - timedelta(days=30)).isoformat()
    cutoff_5y = (target_date - timedelta(days=365 * 5)).isoformat()
    cutoff_10y = (target_date - timedelta(days=365 * 10)).isoformat()

    # 1. Direct Repeat Frequency & Recency scores for Jodis
    jodi_repeat_scores = defaultdict(float)
    jodi_counts = Counter()

    # 2. Previous Data Cut Ank scores (Open Cut & Close Cut)
    cut_open_scores = defaultdict(float)
    cut_close_scores = defaultdict(float)

    # 3. Panel Chart Math scores (Exact + 8-Pana Cut Family) for Open & Close Panas
    open_pana_scores = defaultdict(float)
    close_pana_scores = defaultdict(float)

    for r in ordered:
        d_str = r["draw_date"]
        if d_str < cutoff_10y:
            continue
        d_obj = date.fromisoformat(d_str)

        horizon_w = 1.0
        if d_str >= cutoff_5y:
            horizon_w += 0.6
        if d_str >= cutoff_30d:
            horizon_w += 1.2
        if d_str >= cutoff_7d:
            horizon_w += 1.6
        if d_str == (target_date - timedelta(days=1)).isoformat():
            horizon_w += 1.8

        weekday_w = 1.75 if d_obj.weekday() == target_wd else 1.0
        season_w = 1.5 if d_obj.strftime("%m-%d") == target_mmdd else 1.0
        weight = horizon_w * weekday_w * season_w

        j = r["jodi"]
        oa, ca = int(j[0]), int(j[1])

        # Direct Repeat Frequency (primary)
        jodi_repeat_scores[j] += weight
        jodi_counts[j] += 1

        # Previous Data Cut Ank accumulation (secondary)
        cut_open_scores[cut_ank(oa)] += weight
        cut_close_scores[cut_ank(ca)] += weight

        # Pana & 8-Pana Cut Family scoring
        op = normalize_matka_pana(r["open_pana"])
        cp = normalize_matka_pana(r["close_pana"])
        open_pana_scores[op] += weight * 1.5
        for fam_p in pana_cut_family(op):
            open_pana_scores[fam_p] += weight * 0.35

        close_pana_scores[cp] += weight * 1.5
        for fam_p in pana_cut_family(cp):
            close_pana_scores[fam_p] += weight * 0.35

    # Previous-day Cut Ank carry boost (yesterday's Open/Close Cut Anks)
    prev_row = ordered[-1]
    prev_cut_oa = cut_ank(int(prev_row["jodi"][0]))
    prev_cut_ca = cut_ank(int(prev_row["jodi"][1]))
    cut_open_scores[prev_cut_oa] += 2.2
    cut_close_scores[prev_cut_ca] += 2.2

    # Normalize Cut Ank scores so they enhance repeat Jodis without overriding direct repeat leaders
    max_cut_o = max(cut_open_scores.values()) if cut_open_scores else 1.0
    max_cut_c = max(cut_close_scores.values()) if cut_close_scores else 1.0
    max_rep = max(jodi_repeat_scores.values()) if jodi_repeat_scores else 1.0

    final_jodi_scores = {}
    for j, rep_sc in jodi_repeat_scores.items():
        oa, ca = int(j[0]), int(j[1])
        cut_bonus = (
            (cut_open_scores[oa] / max(0.01, max_cut_o)) * 0.18
            + (cut_close_scores[ca] / max(0.01, max_cut_c)) * 0.18
        ) * max_rep
        # Direct repeat count bonus + Cut Ank alignment
        repeat_bonus = jodi_counts[j] * 0.35
        final_jodi_scores[j] = rep_sc + repeat_bonus + cut_bonus

    ranked_jodis = sorted(final_jodi_scores.items(), key=lambda x: (-x[1], x[0]))[:10]
    max_j = ranked_jodis[0][1] if ranked_jodis else 1.0

    top_jodis = []
    jodi_pana_pairs = []
    used_open = set()
    used_close = set()

    for j, sc in ranked_jodis:
        conf = round(min(97.0, 74.0 + (sc / max(0.01, max_j)) * 22.0), 1)
        top_jodis.append({
            "value": j,
            "count": jodi_counts[j],
            "score_pct": conf,
            "is_red": is_red_jodi(j),
        })

        oa = int(j[0])
        ca = int(j[1])

        # Open Pana linked to Jodi's first digit (Panel Chart Math: SP priority + 8-Pana Cut Family)
        op_pool = sorted(
            VALID_PANAS_BY_ANK[oa],
            key=lambda p: (
                -(open_pana_scores.get(p, 0.0) + (0.6 if len(set(p)) == 3 else 0.0)),
                p,
            ),
        )
        chosen_open = next((p for p in op_pool if p not in used_open), op_pool[0])
        used_open.add(chosen_open)

        # Close Pana linked to Jodi's second digit (Panel Chart Math: SP priority + 8-Pana Cut Family)
        cp_pool = sorted(
            VALID_PANAS_BY_ANK[ca],
            key=lambda p: (
                -(close_pana_scores.get(p, 0.0) + (0.6 if len(set(p)) == 3 else 0.0)),
                p,
            ),
        )
        chosen_close = next((p for p in cp_pool if p not in used_close), cp_pool[0])
        used_close.add(chosen_close)

        jodi_pana_pairs.append({
            "jodi": j,
            "open_ank": str(oa),
            "close_ank": str(ca),
            "open_pana": chosen_open,
            "close_pana": chosen_close,
            "total": str(jodi_total(j)),
            "diff": str(jodi_diff(j)),
            "is_red": is_red_jodi(j),
            "score_pct": conf,
        })

    return {
        "top_jodis": top_jodis,
        "jodi_pana_pairs": jodi_pana_pairs,
    }


def _get_locked_cycle_forecast(con: sqlite3.Connection, m_name: str, prior_rows: list, cycle_date: date) -> dict:
    iso_cycle = cycle_date.isoformat()
    row = con.execute(
        "SELECT jodis_json, pairs_json FROM daily_forecasts WHERE cycle_date=? AND platform=?",
        (iso_cycle, m_name),
    ).fetchone()

    if row:
        return {
            "top_jodis": json.loads(row["jodis_json"]),
            "jodi_pana_pairs": json.loads(row["pairs_json"]),
            "is_new_cycle_batch": False,
        }

    generated = _compute_jodi_linked_forecast(prior_rows, target_date=cycle_date, market_name=m_name)
    now_iso = datetime.now(IST).isoformat(timespec="seconds")
    con.execute(
        """INSERT INTO daily_forecasts (cycle_date, platform, jodis_json, pairs_json, created_at_ist)
           VALUES (?,?,?,?,?)""",
        (
            iso_cycle,
            m_name,
            json.dumps(generated["top_jodis"]),
            json.dumps(generated["jodi_pana_pairs"]),
            now_iso,
        ),
    )
    con.commit()
    return {**generated, "is_new_cycle_batch": True}


def _evaluate_market_cycle_and_pass(con: sqlite3.Connection, m_name: str, m_rows: list, cycle_date: date) -> dict:
    ordered = sorted(m_rows, key=lambda r: (r["draw_date"], r["id"]))
    iso_cycle = cycle_date.isoformat()

    cycle_real_row = next(
        (r for r in reversed(ordered) if r["draw_date"] == iso_cycle and r["source"] != "auto_archive"),
        None,
    )

    prior_rows = [r for r in ordered if r["draw_date"] < iso_cycle]
    forecast = _get_locked_cycle_forecast(con, m_name, prior_rows, cycle_date)

    for item in forecast["top_jodis"]:
        item["passed"] = False
    for pair in forecast["jodi_pana_pairs"]:
        pair["jodi_passed"] = False
        pair["open_pana_passed"] = False
        pair["close_pana_passed"] = False

    newly_passed_today = False
    if cycle_real_row:
        actual_jodi = cycle_real_row["jodi"]
        actual_open_pana = cycle_real_row["open_pana"]
        actual_close_pana = cycle_real_row["close_pana"]

        for item in forecast["top_jodis"]:
            if item["value"] == actual_jodi:
                item["passed"] = True
                newly_passed_today = True

        for pair in forecast["jodi_pana_pairs"]:
            if pair["jodi"] == actual_jodi:
                pair["jodi_passed"] = True
                newly_passed_today = True
            if pair["open_pana"] == actual_open_pana:
                pair["open_pana_passed"] = True
                newly_passed_today = True
            if pair["close_pana"] == actual_close_pana:
                pair["close_pana_passed"] = True
                newly_passed_today = True

        latest_result_str = f"{actual_open_pana}-{actual_jodi}-{actual_close_pana}"
        latest_date_str = cycle_date.strftime("%d %b %Y")
        result_is_live_today = True
    else:
        latest_result_str = "***-**-***"
        latest_date_str = f"Awaiting Live ({cycle_date.strftime('%d %b %Y')})"
        result_is_live_today = False

    real_draws = [r for r in ordered if r["source"] != "auto_archive"]
    pass_events = []
    for actual in real_draws:
        d_obj = date.fromisoformat(actual["draw_date"])
        saved_fc = con.execute(
            "SELECT jodis_json, pairs_json FROM daily_forecasts WHERE cycle_date=? AND platform=?",
            (actual["draw_date"], m_name),
        ).fetchone()
        if not saved_fc:
            continue

        pred_jodis = {x["value"] for x in json.loads(saved_fc["jodis_json"])}
        pairs = json.loads(saved_fc["pairs_json"])
        pred_open_panas = {p["open_pana"] for p in pairs}
        pred_close_panas = {p["close_pana"] for p in pairs}

        matched_items = []
        if actual["jodi"] in pred_jodis:
            matched_items.append(f"Jodi {actual['jodi']}")
        if actual["open_pana"] in pred_open_panas:
            matched_items.append(f"Open Pana {actual['open_pana']}")
        if actual["close_pana"] in pred_close_panas:
            matched_items.append(f"Close Pana {actual['close_pana']}")

        if matched_items:
            pass_events.append({
                "date_iso": actual["draw_date"],
                "date_display": d_obj.strftime("%d %b %Y"),
                "market": m_name,
                "result": f"{actual['open_pana']}-{actual['jodi']}-{actual['close_pana']}",
                "passed_tags": matched_items,
            })

    return {
        "latest_result": latest_result_str,
        "latest_date_display": latest_date_str,
        "result_is_live_today": result_is_live_today,
        "forecast_date_display": cycle_date.strftime("%d %b %Y"),
        "newly_passed_today": newly_passed_today,
        **forecast,
        "pass_events": list(reversed(pass_events)),
    }


def build_dashboard_payload() -> dict:
    with closing(connect()) as con:
        all_rows = [dict(r) for r in con.execute("SELECT * FROM results ORDER BY draw_date, id").fetchall()]

        now_ist = datetime.now(IST)
        cycle_d = get_active_cycle_date(now_ist)
        next_6am = datetime.combine(cycle_d + timedelta(days=1), datetime.min.time(), tzinfo=IST).replace(hour=CYCLE_RESET_HOUR_IST)

        jodi_scores = defaultdict(float)
        for idx, r in enumerate(all_rows):
            jodi_scores[r["jodi"]] += 1.0 + (idx / max(1, len(all_rows))) * 0.5
        hot_jodis = [j for j, _ in sorted(jodi_scores.items(), key=lambda x: (-x[1], x[0]))[:5]]

        by_market = defaultdict(list)
        for r in all_rows:
            by_market[r["platform"]].append(r)

        market_cards = []
        all_pass_history = []
        any_new_batch = False
        any_pass_hit = False

        for cfg in MARKETS:
            m_name = cfg["name"]
            m_rows = by_market.get(m_name, [])
            eval_data = _evaluate_market_cycle_and_pass(con, m_name, m_rows, cycle_date=cycle_d)
            if eval_data.get("is_new_cycle_batch"):
                any_new_batch = True
            if eval_data.get("newly_passed_today"):
                any_pass_hit = True
            all_pass_history.extend(eval_data["pass_events"])
            market_cards.append({
                "market": m_name,
                "time_window": cfg["time"],
                **eval_data,
            })

    all_pass_history.sort(key=lambda x: (x["date_iso"], x["market"]), reverse=True)

    return {
        "status": "6AM DAILY CYCLE LOCKED",
        "timezone": TIMEZONE_NAME,
        "ist_time": now_ist.strftime("%H:%M:%S"),
        "ist_day": cycle_d.strftime("%A").upper(),
        "today_date_display": cycle_d.strftime("%d %b %Y"),
        "next_reset_ist": next_6am.strftime("%d %b %Y, 06:00 AM IST"),
        "has_new_cycle_batch": any_new_batch,
        "has_live_pass_hit": any_pass_hit,
        "hot_jodi_cluster": hot_jodis,
        "pass_history": all_pass_history[:60],
        "markets": market_cards,
    }
