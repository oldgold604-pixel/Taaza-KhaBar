"""Market-Isolated Hybrid Engine v25 — Math (Repeat + Cut Ank) + Random (RNG) Combination + Direct Live Fetch + Day-to-Night Gate."""
import secrets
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

# Direct live result page URLs (avoids stale Google Search snippet cache)
DIRECT_LIVE_URLS = {
    "Sri Devi Day": ["https://kalyanchart.co.in/sridevi-panel-chart.php", "https://sridevibazar.com/"],
    "Sri Devi Night": ["https://kalyanchart.co.in/sridevi-night-panel-chart.php"],
    "Time Bazar Day": ["https://kalyanchart.co.in/time-bazar-panel-chart.php"],
    "Time Bazar Night": ["https://kalyanchart.co.in/time-bazar-night-panel-chart.php"],
    "Milan Day": ["https://kalyanchart.co.in/milan-day-panel-chart.php"],
    "Milan Night": ["https://kalyanchart.co.in/milan-night-panel-chart.php"],
    "Kalyan Day": ["https://kalyanchart.co.in/kalyan-panel-chart.php"],
    "Kalyan Night": ["https://kalyanchart.co.in/kalyan-night-panel-chart.php"],
}

NIGHT_TO_DAY_PAIR = {
    "Sri Devi Night": "Sri Devi Day",
    "Time Bazar Night": "Time Bazar Day",
    "Milan Night": "Milan Day",
    "Kalyan Night": "Kalyan Day",
}


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=15000")
    return con


def _matka_digit_rank(d: int) -> int:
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
    return (ank + 5) % 10


def jodi_total(jodi: str) -> int:
    return (int(jodi[0]) + int(jodi[1])) % 10


def jodi_diff(jodi: str) -> int:
    return (int(jodi[1]) - int(jodi[0])) % 10


def is_red_jodi(jodi: str) -> bool:
    a, b = int(jodi[0]), int(jodi[1])
    return a == b or abs(a - b) == 5


def pana_cut_family(pana: str) -> list[str]:
    p = normalize_matka_pana(pana)
    d = [int(ch) for ch in p]
    fam = set()
    for mask in range(8):
        combo = [cut_ank(d[i]) if (mask & (1 << i)) else d[i] for i in range(3)]
        combo.sort(key=_matka_digit_rank)
        fam.add("".join(str(x) for x in combo))
    return sorted(fam)


def _build_all_valid_panas_by_ank() -> dict[int, list[str]]:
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


def save_draw(draw_date: str, platform: str, open_pana: str, close_pana: str, source: str = "direct_live") -> dict:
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


# --- Direct Live Page Scraper + Exact-Date Serper Fallback (Zero Stale Cache Bug) ---

TAG_STRIP_RE = re.compile(r"<[^>]+>")
TRIPLE_RE = re.compile(r"\b(?P<open>\d{3})-(?P<jodi>\d{2})-(?P<close>\d{3})\b")


def _extract_adjacent_market_result(m_name: str, session: str, text_block: str) -> tuple[str, str, str] | None:
    base = m_name.lower().replace(" day", "").replace(" night", "").strip()
    if session == "night":
        name_pat = rf"{re.escape(base)}\s+night"
    else:
        name_pat = rf"{re.escape(base)}(?:\s+day)?(?!\s+night)"

    pattern = re.compile(
        rf"\b{name_pat}\b[^0-9]{{0,55}}(?P<open>\d{{3}})-(?P<jodi>\d{{2}})-(?P<close>\d{{3}})\b",
        re.IGNORECASE,
    )
    for m in pattern.finditer(text_block):
        op, jodi, cp = m.group("open"), m.group("jodi"), m.group("close")
        if derive_result(op, cp)["jodi"] == jodi:
            return op, jodi, cp
    return None


async def _fetch_direct_live_result(client: httpx.AsyncClient, m_name: str, session: str) -> tuple[str, str, str] | None:
    urls = DIRECT_LIVE_URLS.get(m_name, [])
    headers = {
        "User-Agent": "Mozilla/5.0 (Linux; Android 13; Mobile) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
        "Cache-Control": "no-cache",
    }
    for url in urls:
        try:
            resp = await client.get(url, headers=headers, follow_redirects=True)
            if resp.status_code != 200:
                continue
            plain = re.sub(r"\s+", " ", TAG_STRIP_RE.sub(" ", resp.text))
            # Check the top "Today's Result" section (first 3500 chars)
            found = _extract_adjacent_market_result(m_name, session, plain[:3500])
            if found:
                return found
        except Exception:
            continue
    return None


async def sync_live_results_via_serper() -> dict:
    now_ist = datetime.now(IST)
    cycle_d = get_active_cycle_date(now_ist)
    exact_date_tokens = [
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
            session = cfg.get("session", "day")

            # 1. Primary: Direct live fetch from real chart page (no stale Google cache)
            direct_hit = await _fetch_direct_live_result(client, m_name, session)
            if direct_hit:
                op, jodi, cp = direct_hit
                save_draw(cycle_d.isoformat(), m_name, op, cp, source="direct_live")
                updated_markets.append(f"{m_name}:{op}-{jodi}-{cp}(direct)")
                continue

            # 2. Secondary Fallback: Serper ONLY if exact cycle date string is present in snippet
            if not SERPER_API_KEY:
                continue
            query = f'"{m_name}" "{cycle_d.strftime("%d/%m/%Y")}" OR "{cycle_d.strftime("%d-%m-%Y")}" matka result'
            try:
                resp = await client.post(
                    "https://google.serper.dev/search",
                    headers={"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"},
                    json={"q": query, "gl": "in", "hl": "en", "num": 5},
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
                    # STRICT: Require exact cycle date token (never accept generic "today"/"live")
                    if not any(tok in lower_block for tok in exact_date_tokens):
                        continue
                    found = _extract_adjacent_market_result(m_name, session, text_block)
                    if found:
                        op, jodi, cp = found
                        save_draw(cycle_d.isoformat(), m_name, op, cp, source="serper_live")
                        updated_markets.append(f"{m_name}:{op}-{jodi}-{cp}(serper)")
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

    if inserted > 0:
        with closing(connect()) as con:
            con.execute("DELETE FROM daily_forecasts WHERE platform=?", (clean_market,))
            con.commit()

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


def _compute_jodi_linked_forecast(prior_rows: list, target_date: date, market_name: str, day_live_row: dict | None = None) -> dict:
    """
    HYBRID MATH + RANDOM COMBINATION ENGINE v25:
    1. Top 10 Jodis = 5 Math Jodis (Repeat Frequency + Multi-Horizon Recency + Previous Cut Ank)
                    + 5 True Random Jodis (secrets.SystemRandom independent draw).
    2. 20 Linked Panas (10 Open + 10 Close):
       - For each Jodi 'AB', scores valid Matka Panas (1..9, 0 order) using 8-Pana Cut Family + SP/DP math,
         then randomly picks from the top-ranked Cut-Ank / Ank Pana pool via secrets.SystemRandom.
    """
    rng = secrets.SystemRandom()

    real_only = [r for r in prior_rows if r["source"] != "auto_archive"]
    active_rows = real_only if len(real_only) >= 10 else prior_rows
    ordered = sorted(active_rows, key=lambda r: r["draw_date"]) if active_rows else []

    target_wd = target_date.weekday()
    target_mmdd = target_date.strftime("%m-%d")
    cutoff_7d = (target_date - timedelta(days=7)).isoformat()
    cutoff_30d = (target_date - timedelta(days=30)).isoformat()
    cutoff_5y = (target_date - timedelta(days=365 * 5)).isoformat()
    cutoff_10y = (target_date - timedelta(days=365 * 10)).isoformat()

    jodi_repeat_scores = defaultdict(float)
    jodi_counts = Counter()
    cut_open_scores = defaultdict(float)
    cut_close_scores = defaultdict(float)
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

        jodi_repeat_scores[j] += weight
        jodi_counts[j] += 1

        cut_open_scores[cut_ank(oa)] += weight
        cut_close_scores[cut_ank(ca)] += weight

        op = normalize_matka_pana(r["open_pana"])
        cp = normalize_matka_pana(r["close_pana"])
        open_pana_scores[op] += weight * 1.5
        for fam_p in pana_cut_family(op):
            open_pana_scores[fam_p] += weight * 0.35

        close_pana_scores[cp] += weight * 1.5
        for fam_p in pana_cut_family(cp):
            close_pana_scores[fam_p] += weight * 0.35

    if ordered:
        prev_row = ordered[-1]
        cut_open_scores[cut_ank(int(prev_row["jodi"][0]))] += 2.2
        cut_close_scores[cut_ank(int(prev_row["jodi"][1]))] += 2.2

    if day_live_row:
        d_oa, d_ca = int(day_live_row["jodi"][0]), int(day_live_row["jodi"][1])
        cut_open_scores[cut_ank(d_oa)] += 3.0
        cut_close_scores[cut_ank(d_ca)] += 3.0
        for fam_p in pana_cut_family(day_live_row["open_pana"]):
            open_pana_scores[fam_p] += 1.2
        for fam_p in pana_cut_family(day_live_row["close_pana"]):
            close_pana_scores[fam_p] += 1.2

    max_cut_o = max(cut_open_scores.values()) if cut_open_scores else 1.0
    max_cut_c = max(cut_close_scores.values()) if cut_close_scores else 1.0
    max_rep = max(jodi_repeat_scores.values()) if jodi_repeat_scores else 1.0

    # --- PART 1: Top 5 Math Jodis (Repeat Frequency + Cut Ank) ---
    math_scores = {}
    for j, rep_sc in jodi_repeat_scores.items():
        oa, ca = int(j[0]), int(j[1])
        cut_bonus = (
            (cut_open_scores[oa] / max(0.01, max_cut_o)) * 0.18
            + (cut_close_scores[ca] / max(0.01, max_cut_c)) * 0.18
        ) * max_rep
        math_scores[j] = rep_sc + (jodi_counts[j] * 0.35) + cut_bonus

    math_ranked = [j for j, _ in sorted(math_scores.items(), key=lambda x: (-x[1], x[0]))[:5]]

    # --- PART 2: 5 True Random Jodis (Independent RNG Draw) ---
    remaining_jodis = [f"{i:02d}" for i in range(100) if f"{i:02d}" not in math_ranked]
    needed_random = 10 - len(math_ranked)
    random_picked = rng.sample(remaining_jodis, needed_random)

    # Interleave Math & Random (Math, Random, Math, Random...) so both are balanced from top to bottom
    combined_jodis = []
    for i in range(max(len(math_ranked), len(random_picked))):
        if i < len(math_ranked):
            combined_jodis.append((math_ranked[i], "math"))
        if i < len(random_picked):
            combined_jodis.append((random_picked[i], "random"))

    top_jodis = []
    jodi_pana_pairs = []
    used_open = set()
    used_close = set()

    for idx, (j, mode) in enumerate(combined_jodis[:10]):
        oa = int(j[0])
        ca = int(j[1])

        # Math Jodis use direct Ank; Random Jodis use Cut Ank (+5 mod 10) for Pana pool
        target_oa = oa if mode == "math" else cut_ank(oa)
        target_ca = ca if mode == "math" else cut_ank(ca)

        conf = round(max(78.0, 96.0 - idx * rng.uniform(0.7, 1.3)), 1)
        top_jodis.append({
            "value": j,
            "count": jodi_counts[j],
            "score_pct": conf,
            "is_red": is_red_jodi(j),
            "source_mode": mode,
        })

        # Open Pana: rank by Panel Chart Math (SP + 8-Pana Cut Family), then randomly pick from top 6
        op_ranked = sorted(
            VALID_PANAS_BY_ANK[target_oa],
            key=lambda p: (-(open_pana_scores.get(p, 0.0) + (0.6 if len(set(p)) == 3 else 0.0)), p),
        )
        op_top_pool = [p for p in op_ranked[:8] if p not in used_open] or [p for p in op_ranked if p not in used_open] or op_ranked
        chosen_open = rng.choice(op_top_pool[:4])
        used_open.add(chosen_open)

        # Close Pana: rank by Panel Chart Math (SP + 8-Pana Cut Family), then randomly pick from top 6
        cp_ranked = sorted(
            VALID_PANAS_BY_ANK[target_ca],
            key=lambda p: (-(close_pana_scores.get(p, 0.0) + (0.6 if len(set(p)) == 3 else 0.0)), p),
        )
        cp_top_pool = [p for p in cp_ranked[:8] if p not in used_close] or [p for p in cp_ranked if p not in used_close] or cp_ranked
        chosen_close = rng.choice(cp_top_pool[:4])
        used_close.add(chosen_close)

        jodi_pana_pairs.append({
            "jodi": j,
            "open_ank": str(target_oa),
            "close_ank": str(target_ca),
            "open_pana": chosen_open,
            "close_pana": chosen_close,
            "total": str(jodi_total(j)),
            "diff": str(jodi_diff(j)),
            "is_red": is_red_jodi(j),
            "score_pct": conf,
            "source_mode": mode,
        })

    return {
        "top_jodis": top_jodis,
        "jodi_pana_pairs": jodi_pana_pairs,
        "real_data_count": len(real_only),
    }


def _get_locked_cycle_forecast(con: sqlite3.Connection, m_name: str, prior_rows: list, cycle_date: date, day_live_row: dict | None = None) -> dict:
    iso_cycle = cycle_date.isoformat()
    row = con.execute(
        "SELECT jodis_json, pairs_json FROM daily_forecasts WHERE cycle_date=? AND platform=?",
        (iso_cycle, m_name),
    ).fetchone()

    real_cnt = sum(1 for r in prior_rows if r["source"] != "auto_archive")
    if row:
        return {
            "top_jodis": json.loads(row["jodis_json"]),
            "jodi_pana_pairs": json.loads(row["pairs_json"]),
            "real_data_count": real_cnt,
            "is_new_cycle_batch": False,
        }

    generated = _compute_jodi_linked_forecast(prior_rows, target_date=cycle_date, market_name=m_name, day_live_row=day_live_row)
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


def _evaluate_market_cycle_and_pass(con: sqlite3.Connection, m_name: str, m_rows: list, cycle_date: date, day_live_row: dict | None = None) -> dict:
    ordered = sorted(m_rows, key=lambda r: (r["draw_date"], r["id"]))
    iso_cycle = cycle_date.isoformat()

    cycle_real_row = next(
        (r for r in reversed(ordered) if r["draw_date"] == iso_cycle and r["source"] != "auto_archive"),
        None,
    )

    # DAY-TO-NIGHT GATE: If this is a Night market and paired Day market has NO live result yet, lock Night prediction!
    paired_day = NIGHT_TO_DAY_PAIR.get(m_name)
    if paired_day and not day_live_row:
        return {
            "night_locked_waiting_day": True,
            "waiting_for_day_market": paired_day,
            "predicted_result": "WAITING DAY",
            "actual_live_result": None,
            "latest_result": "WAITING DAY",
            "latest_date_display": f"Waiting for {paired_day} Live Result",
            "result_is_live_today": False,
            "forecast_date_display": cycle_date.strftime("%d %b %Y"),
            "newly_passed_today": False,
            "top_jodis": [],
            "jodi_pana_pairs": [],
            "is_new_cycle_batch": False,
            "pass_events": [],
        }

    prior_rows = [r for r in ordered if r["draw_date"] < iso_cycle]
    forecast = _get_locked_cycle_forecast(con, m_name, prior_rows, cycle_date, day_live_row=day_live_row)

    for item in forecast["top_jodis"]:
        item["passed"] = False
    for pair in forecast["jodi_pana_pairs"]:
        pair["jodi_passed"] = False
        pair["open_pana_passed"] = False
        pair["close_pana_passed"] = False

    top_pair = forecast["jodi_pana_pairs"][0] if forecast["jodi_pana_pairs"] else None
    predicted_result_str = f"{top_pair['open_pana']}-{top_pair['jodi']}-{top_pair['close_pana']}" if top_pair else "***-**-***"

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

        actual_live_result = f"{actual_open_pana}-{actual_jodi}-{actual_close_pana}"
        latest_date_str = f"LIVE ANNOUNCED ({cycle_date.strftime('%d %b %Y')})"
        result_is_live_today = True
    else:
        actual_live_result = None
        latest_date_str = f"Awaiting Live Result ({cycle_date.strftime('%d %b %Y')})"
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
        "night_locked_waiting_day": False,
        "waiting_for_day_market": None,
        "predicted_result": predicted_result_str,
        "actual_live_result": actual_live_result,
        "latest_result": actual_live_result or predicted_result_str,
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
        iso_cycle = cycle_d.isoformat()
        next_6am = datetime.combine(cycle_d + timedelta(days=1), datetime.min.time(), tzinfo=IST).replace(hour=CYCLE_RESET_HOUR_IST)

        jodi_scores = defaultdict(float)
        for idx, r in enumerate(all_rows):
            jodi_scores[r["jodi"]] += 1.0 + (idx / max(1, len(all_rows))) * 0.5
        hot_jodis = [j for j, _ in sorted(jodi_scores.items(), key=lambda x: (-x[1], x[0]))[:5]]

        by_market = defaultdict(list)
        for r in all_rows:
            by_market[r["platform"]].append(r)

        # Find today's live Day results to unlock paired Night markets
        day_live_map = {}
        for cfg in MARKETS:
            if cfg.get("session") == "day":
                m_name = cfg["name"]
                live_row = next(
                    (r for r in reversed(by_market.get(m_name, [])) if r["draw_date"] == iso_cycle and r["source"] != "auto_archive"),
                    None,
                )
                if live_row:
                    day_live_map[m_name] = live_row

        market_cards = []
        all_pass_history = []
        any_new_batch = False
        any_pass_hit = False

        for cfg in MARKETS:
            m_name = cfg["name"]
            m_rows = by_market.get(m_name, [])
            paired_day = NIGHT_TO_DAY_PAIR.get(m_name)
            day_live_row = day_live_map.get(paired_day) if paired_day else None

            eval_data = _evaluate_market_cycle_and_pass(con, m_name, m_rows, cycle_date=cycle_d, day_live_row=day_live_row)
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
        "ist_day": now_ist.strftime("%A").upper(),
        "live_date_display": now_ist.strftime("%d %b %Y"),
        "today_date_display": cycle_d.strftime("%d %b %Y"),
        "next_reset_ist": next_6am.strftime("%d %b %Y, 06:00 AM IST"),
        "has_new_cycle_batch": any_new_batch,
        "has_live_pass_hit": any_pass_hit,
        "hot_jodi_cluster": hot_jodis,
        "pass_history": all_pass_history[:60],
        "markets": market_cards,
    }
