"""
브리핑용 검색 트렌드 수집기 v2
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
핵심 원칙:
  네이버 데이터랩·구글 트렌드는 요청 기간의 최고값을 100으로 정규화하므로
  한 번 요청 안에서만 avg7·change_pct를 계산한다.
  서로 다른 요청에서 받은 값끼리는 절대 섞지 않는다.

수집 모드:
  백필(첫 실행): 90일치 한 번에 요청 → 같은 창 안에서 avg7 계산 (day 8부터 값 존재)
  일일:         최근 30일을 통째로 재요청 → 해당 30일 행을 덮어씀

저장 열: TREND_COLS (request_window 열로 어느 요청인지 추적)
"""

import csv
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

load_dotenv()
CLIENT_ID     = os.getenv("NAVER_CLIENT_ID",     "").strip()
CLIENT_SECRET = os.getenv("NAVER_CLIENT_SECRET", "").strip()

BASE_DIR        = Path(__file__).resolve().parent
KEYWORDS_CSV    = BASE_DIR / "data" / "briefing_keywords.csv"
TRENDS_CSV      = BASE_DIR / "data" / "briefing_trends.csv"
SUMMARY_JSON    = BASE_DIR / "data" / "trends_summary.json"
NAVER_API_URL   = "https://openapi.naver.com/v1/datalab/search"
BATCH_SIZE         = 5     # 네이버 최대 5 주제어 / 요청
NAVER_SLEEP        = 1.0   # 배치 사이 대기(초)
GOOGLE_SLEEP       = 1.0   # 배치 사이 대기(초)
GOOGLE_RETRY_SLEEP = 60    # 429 발생 시 대기(초)
GOOGLE_MAX_RETRY   = 3     # 최대 재시도 횟수
BACKFILL_DAYS      = 90    # 첫 실행 백필 기간
DAILY_DAYS         = 30    # 일일 수집 창 (30일)

TREND_COLS = [
    "collected_at",   # 수집 실행 시각
    "date_basis",     # 데이터 기준일 (출처별로 다를 수 있음)
    "source",         # naver / google
    "layer",          # A / B / C / PILOT
    "group_name",     # 주제어 묶음 이름
    "priority",       # 우선 / 관찰 / 비교
    "value",          # 정규화 관심도 (해당 요청 창 기준 100)
    "avg7",           # 직전 7일 평균 (같은 요청 창 안에서 계산)
    "change_pct",     # (value - avg7) / avg7 * 100
    "is_zero",        # value == 0 이면 "true"
    "fetch_status",   # ok / error: ...
    "request_window", # 이 행을 만든 요청의 창: "YYYY-MM-DD~YYYY-MM-DD"
]


# ── CSV 헬퍼 ──────────────────────────────────────────────────────────────────

def _load_keywords() -> list[dict]:
    rows: list[dict] = []
    with open(KEYWORDS_CSV, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r.get("status", "").strip() != "제외":
                rows.append(r)
    return rows


def _ensure_trends_csv():
    if not TRENDS_CSV.exists():
        pd.DataFrame(columns=TREND_COLS).to_csv(TRENDS_CSV, index=False, encoding="utf-8-sig")


def _load_trends() -> pd.DataFrame:
    _ensure_trends_csv()
    df = pd.read_csv(TRENDS_CSV, dtype=str)
    if df.empty or "date_basis" not in df.columns:
        return pd.DataFrame(columns=TREND_COLS)
    return df


def _needs_backfill() -> bool:
    if not TRENDS_CSV.exists():
        return True
    df = _load_trends()
    # ok 행이 하나라도 있으면 백필 불필요
    return df.empty or not (df.get("fetch_status", pd.Series()) == "ok").any()


def _upsert_rows(new_rows: list[dict], window_start: str, window_end: str):
    """
    group_name + source 별로 window_start~window_end 범위의 기존 행을 제거하고
    new_rows 를 삽입.  서로 다른 요청 창의 행은 건드리지 않는다.
    """
    df_old = _load_trends()
    df_new = pd.DataFrame(new_rows, columns=TREND_COLS)

    if df_old.empty:
        df_new.to_csv(TRENDS_CSV, index=False, encoding="utf-8-sig")
        return len(df_new)

    # 이번 요청이 덮어쓸 group_name+source 목록
    affected_keys = set(zip(df_new["group_name"], df_new["source"]))
    ws = pd.Timestamp(window_start)
    we = pd.Timestamp(window_end)
    df_old["_date"] = pd.to_datetime(df_old["date_basis"], errors="coerce")

    # 같은 group_name+source + 같은 창 안에 있는 기존 행 제거
    keep_mask = ~(
        df_old.apply(lambda r: (r["group_name"], r["source"]) in affected_keys, axis=1)
        & (df_old["_date"] >= ws)
        & (df_old["_date"] <= we)
    )
    df_kept = df_old[keep_mask].drop(columns=["_date"])
    combined = pd.concat([df_kept, df_new], ignore_index=True)
    combined.to_csv(TRENDS_CSV, index=False, encoding="utf-8-sig")
    return len(df_new)


# ── 같은 창 안에서 avg7·change_pct 계산 ────────────────────────────────────────

def _add_window_stats(records_by_group: dict[str, list[tuple]]) -> dict[str, list[tuple]]:
    """
    records_by_group: { group_name: [(date_str, value), ...] }  날짜 오름차순 정렬 가정
    반환: { group_name: [(date_str, value, avg7, change_pct), ...] }

    avg7 = 직전 7일(i-7 ~ i-1 인덱스)의 value 평균
    change_pct = (value - avg7) / avg7 * 100  (avg7 == 0 이면 None)
    day 1~7 은 avg7 / change_pct = None (창 안에 직전 7일이 없음)
    """
    result: dict[str, list[tuple]] = {}
    for group, pts in records_by_group.items():
        pts_sorted = sorted(pts, key=lambda x: x[0])
        enriched = []
        for i, (date, val) in enumerate(pts_sorted):
            if i < 7:
                avg7 = None
                chg  = None
            else:
                window_vals = [v for _, v in pts_sorted[i-7:i] if v is not None]
                if window_vals:
                    avg7 = sum(window_vals) / len(window_vals)
                    chg  = (val - avg7) / avg7 * 100 if avg7 != 0 else None
                else:
                    avg7 = None
                    chg  = None
            enriched.append((date, val, avg7, chg))
        result[group] = enriched
    return result


# ── 네이버 데이터랩 ────────────────────────────────────────────────────────────

def _naver_kw_group(row: dict) -> dict:
    synonyms = [kw.strip() for kw in row["keywords"].split("|") if kw.strip()]
    return {"groupName": row["group_name"], "keywords": synonyms}


def _naver_fetch_batch(keyword_rows: list[dict], start_date: str, end_date: str) -> list:
    if not CLIENT_ID or not CLIENT_SECRET:
        raise RuntimeError("NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 없음")
    headers = {
        "X-Naver-Client-Id":     CLIENT_ID,
        "X-Naver-Client-Secret": CLIENT_SECRET,
        "Content-Type":          "application/json",
    }
    body = {
        "startDate":     start_date,
        "endDate":       end_date,
        "timeUnit":      "date",
        "keywordGroups": [_naver_kw_group(r) for r in keyword_rows],
    }
    resp = requests.post(NAVER_API_URL, headers=headers, json=body, timeout=20)
    if resp.status_code == 401:
        raise RuntimeError("API 키 오류 — NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 확인")
    if resp.status_code == 429:
        raise RuntimeError("429 Too Many Requests")
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:80]}")
    return resp.json().get("results", [])


def collect_naver(keyword_rows: list[dict], days_back: int) -> tuple[list[dict], list[str]]:
    """
    days_back 기간을 한 창으로 요청 → 창 안에서 avg7·change_pct 계산.
    반환: (새 행 목록, 실패 묶음 목록)
    """
    if not CLIENT_ID or not CLIENT_SECRET:
        print("  ❌ NAVER API 키 없음 — 네이버 수집 건너뜀")
        return [], []

    end_dt    = datetime.today()
    start_dt  = end_dt - timedelta(days=days_back)
    start_str = start_dt.strftime("%Y-%m-%d")
    end_str   = end_dt.strftime("%Y-%m-%d")
    req_win   = f"{start_str}~{end_str}"
    now_str   = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    row_map   = {r["group_name"]: r for r in keyword_rows}

    print(f"  [네이버] 창 {req_win}  /  {len(keyword_rows)}개 주제어")

    # 창 별 raw 데이터 수집: group_name → [(date, value), ...]
    raw: dict[str, list[tuple]] = {}
    failed: list[str] = []

    for i in range(0, len(keyword_rows), BATCH_SIZE):
        batch = keyword_rows[i : i + BATCH_SIZE]
        try:
            results = _naver_fetch_batch(batch, start_str, end_str)
        except RuntimeError as e:
            for row in batch:
                failed.append(f"naver/{row['group_name']}: {e}")
            if i + BATCH_SIZE < len(keyword_rows):
                time.sleep(NAVER_SLEEP)
            continue

        for result in results:
            gname = result.get("title", "")
            pts   = [(pt["period"][:10], float(pt.get("ratio", 0))) for pt in result.get("data", [])]
            raw[gname] = pts

        if i + BATCH_SIZE < len(keyword_rows):
            time.sleep(NAVER_SLEEP)

    # 창 안에서 avg7·change_pct 계산
    enriched = _add_window_stats(raw)

    all_records: list[dict] = []
    for gname, pts in enriched.items():
        orig = row_map.get(gname, {})
        for date_str, val, avg7, chg in pts:
            all_records.append({
                "collected_at":   now_str,
                "date_basis":     date_str,
                "source":         "naver",
                "layer":          orig.get("layer", ""),
                "group_name":     gname,
                "priority":       orig.get("priority", ""),
                "value":          round(val, 4),
                "avg7":           round(avg7, 4) if avg7 is not None else "",
                "change_pct":     round(chg, 2)  if chg  is not None else "",
                "is_zero":        "true" if val == 0 else "false",
                "fetch_status":   "ok",
                "request_window": req_win,
            })

    # 실패 묶음도 오류 행으로 기록
    for fail_desc in failed:
        parts    = fail_desc.split("/", 1)
        gname    = parts[1].split(":")[0].strip() if len(parts) > 1 else "unknown"
        orig     = row_map.get(gname, {})
        all_records.append({
            "collected_at":   now_str,
            "date_basis":     end_str,
            "source":         "naver",
            "layer":          orig.get("layer", ""),
            "group_name":     gname,
            "priority":       orig.get("priority", ""),
            "value":          "",
            "avg7":           "",
            "change_pct":     "",
            "is_zero":        "",
            "fetch_status":   f"error: {fail_desc[:100]}",
            "request_window": req_win,
        })

    return all_records, failed


# ── 구글 트렌드 ───────────────────────────────────────────────────────────────

def _google_fetch_batch_with_retry(terms: list[str], timeframe: str) -> pd.DataFrame:
    try:
        from pytrends.request import TrendReq
    except ImportError:
        raise RuntimeError("pytrends 미설치")

    pytrends  = TrendReq(hl="ko-KR", tz=540, timeout=(10, 30), retries=2, backoff_factor=0.5)
    last_exc  = None
    for attempt in range(GOOGLE_MAX_RETRY + 1):
        try:
            pytrends.build_payload(terms, timeframe=timeframe, geo="KR")
            df = pytrends.interest_over_time()
            if "isPartial" in df.columns:
                df = df.drop(columns=["isPartial"])
            return df
        except Exception as exc:
            last_exc = exc
            msg = str(exc)
            if "429" in msg or "too many requests" in msg.lower():
                if attempt < GOOGLE_MAX_RETRY:
                    print(f"  ⚠️  구글 429 → {GOOGLE_RETRY_SLEEP}초 대기 ({attempt+1}/{GOOGLE_MAX_RETRY})")
                    time.sleep(GOOGLE_RETRY_SLEEP)
                else:
                    print("  ❌ 구글 429 최대 재시도 초과")
                    return pd.DataFrame()
            else:
                print(f"  ⚠️  구글 오류 ({attempt+1}): {msg[:60]}")
                if attempt < GOOGLE_MAX_RETRY:
                    time.sleep(5)
                else:
                    return pd.DataFrame()
    return pd.DataFrame()


def collect_google(keyword_rows: list[dict], months_back: int) -> tuple[list[dict], list[str]]:
    """
    months_back 기간을 한 창으로 요청 → 창 안에서 avg7·change_pct 계산.
    google_term 없는 행은 건너뜀.
    반환: (새 행 목록, 실패 term 목록)
    """
    google_rows = [r for r in keyword_rows if r.get("google_term", "").strip()]
    if not google_rows:
        print("  [구글] google_term 있는 항목 없음 — 건너뜀")
        return [], []

    term_to_row = {r["google_term"].strip(): r for r in google_rows}
    terms       = list(term_to_row.keys())
    timeframe   = f"today {months_back}-m"
    # 구글은 today N-m 창의 실제 날짜를 반환하므로 창 문자열은 approximation
    end_dt    = datetime.today()
    start_dt  = end_dt - timedelta(days=months_back * 30)
    req_win   = f"{start_dt.strftime('%Y-%m-%d')}~{end_dt.strftime('%Y-%m-%d')}"
    now_str   = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    print(f"  [구글] {len(terms)}개 google_term  /  timeframe={timeframe}")

    raw: dict[str, list[tuple]] = {}
    failed: list[str] = []

    for i in range(0, len(terms), BATCH_SIZE):
        batch = terms[i : i + BATCH_SIZE]
        df    = _google_fetch_batch_with_retry(batch, timeframe)

        if df.empty:
            for term in batch:
                failed.append(f"google/{term_to_row[term]['group_name']}: 구글 응답 없음")
        else:
            for term in batch:
                if term not in df.columns:
                    failed.append(f"google/{term_to_row[term]['group_name']}: 컬럼 없음")
                    continue
                gname = term_to_row[term]["group_name"]
                pts   = [(idx.strftime("%Y-%m-%d"), float(val)) for idx, val in df[term].items()]
                raw[gname] = pts

        if i + BATCH_SIZE < len(terms):
            time.sleep(GOOGLE_SLEEP)

    enriched = _add_window_stats(raw)

    all_records: list[dict] = []
    for gname, pts in enriched.items():
        orig_term = next((t for t, r in term_to_row.items() if r["group_name"] == gname), "")
        orig      = term_to_row.get(orig_term, {})
        for date_str, val, avg7, chg in pts:
            all_records.append({
                "collected_at":   now_str,
                "date_basis":     date_str,
                "source":         "google",
                "layer":          orig.get("layer", ""),
                "group_name":     gname,
                "priority":       orig.get("priority", ""),
                "value":          round(val, 4),
                "avg7":           round(avg7, 4) if avg7 is not None else "",
                "change_pct":     round(chg, 2)  if chg  is not None else "",
                "is_zero":        "true" if val == 0 else "false",
                "fetch_status":   "ok",
                "request_window": req_win,
            })

    for fail_desc in failed:
        parts = fail_desc.split("/", 1)
        gname = parts[1].split(":")[0].strip() if len(parts) > 1 else "unknown"
        orig  = next((r for r in google_rows if r["group_name"] == gname), {})
        all_records.append({
            "collected_at":   now_str,
            "date_basis":     end_dt.strftime("%Y-%m-%d"),
            "source":         "google",
            "layer":          orig.get("layer", ""),
            "group_name":     gname,
            "priority":       orig.get("priority", ""),
            "value":          "",
            "avg7":           "",
            "change_pct":     "",
            "is_zero":        "",
            "fetch_status":   f"error: {fail_desc[:100]}",
            "request_window": req_win,
        })

    return all_records, failed


# ── trends_summary.json ────────────────────────────────────────────────────────

def build_summary():
    """
    선정 규칙 (가장 최근 요청 데이터 기준):
      1. 네이버를 기본 출처로 삼음 — 구글 단독 후보 불가
      2. avg7 < 10 인 행 제외 (기준값 너무 작으면 증감률 의미 없음)
      3. 최근 7행 중 value==0 이 3일 이상인 묶음 제외
      4. 상위 8개 (change_pct >= +20%) 선정
      5. 같은 묶음의 구글 change_pct >= +10% 이면 google_also_rising=true 로 함께 표시
      6. 3개 미만이면 상위 3개를 is_minor=true 로 채움
      7. 각 항목에 avg7, latest_value, zero_days_7 포함
    """
    df = _load_trends()
    if df.empty:
        SUMMARY_JSON.write_text(
            json.dumps({"generated_at": datetime.now().isoformat(), "items": [], "note": "데이터 없음"},
                       ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print("  [summary] 데이터 없음 → 빈 JSON")
        return

    df["value"]           = pd.to_numeric(df["value"],           errors="coerce")
    df["avg7"]            = pd.to_numeric(df["avg7"],            errors="coerce")
    df["change_pct"]      = pd.to_numeric(df["change_pct"],      errors="coerce")
    df["date_basis"]      = pd.to_datetime(df["date_basis"],     errors="coerce")
    df["collected_at_dt"] = pd.to_datetime(df["collected_at"],   errors="coerce")

    df_ok = df[
        (df["fetch_status"] == "ok") &
        (df["priority"].str.strip() != "비교")
    ].copy()

    # group_name+source 별 최신 collected_at 의 모든 행 선택
    latest_coll = (
        df_ok.dropna(subset=["collected_at_dt"])
             .groupby(["group_name", "source"])["collected_at_dt"]
             .max()
             .reset_index()
             .rename(columns={"collected_at_dt": "max_coll"})
    )
    df_latest = df_ok.merge(latest_coll, on=["group_name", "source"])
    df_latest  = df_latest[df_latest["collected_at_dt"] == df_latest["max_coll"]]

    # group_name+source 별 통계 계산
    def _group_stats(grp):
        g = grp.sort_values("date_basis", ascending=True)
        last_row  = g.iloc[-1]
        last_7    = g.tail(7)
        zero_days = int((last_7["value"] == 0).sum()) + int(last_7["value"].isna().sum())
        return pd.Series({
            "latest_value": last_row["value"],
            "latest_date":  last_row["date_basis"],
            "avg7":         last_row["avg7"],
            "change_pct":   last_row["change_pct"],
            "zero_days_7":  zero_days,
            "layer":        last_row["layer"],
        })

    stats = (
        df_latest.groupby(["group_name", "source"])
                 .apply(_group_stats)
                 .reset_index()
    )

    naver_stats  = stats[stats["source"] == "naver"].copy()
    google_stats = stats[stats["source"] == "google"].copy()

    # 필터: avg7 >= 10, zero_days_7 < 3, change_pct 존재
    naver_cand = naver_stats[
        naver_stats["avg7"].notna() &
        (naver_stats["avg7"] >= 10) &
        (naver_stats["zero_days_7"] < 3) &
        naver_stats["change_pct"].notna()
    ].sort_values("change_pct", ascending=False)

    # keywords.csv 에서 companies·vendors 연결
    kw_map: dict[str, dict] = {}
    if KEYWORDS_CSV.exists():
        with open(KEYWORDS_CSV, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                kw_map[row["group_name"]] = row

    def _build_item(row, is_minor: bool) -> dict:
        gname = row["group_name"]
        orig  = kw_map.get(gname, {})

        # 구글 동반 상승 체크 (change_pct >= 10%)
        g_rows = google_stats[google_stats["group_name"] == gname]
        google_also_rising = False
        google_change_pct  = None
        if not g_rows.empty:
            g = g_rows.iloc[0]
            if pd.notna(g["change_pct"]) and float(g["change_pct"]) >= 10.0:
                google_also_rising = True
                google_change_pct  = round(float(g["change_pct"]), 2)

        return {
            "group_name":         gname,
            "source":             "naver",
            "change_pct":         round(float(row["change_pct"]), 2),
            "latest_value":       round(float(row["latest_value"]), 2),
            "avg7":               round(float(row["avg7"]), 2),
            "zero_days_7":        int(row["zero_days_7"]),
            "date_basis":         row["latest_date"].strftime("%Y-%m-%d"),
            "layer":              row.get("layer", orig.get("layer", "")),
            "companies":          orig.get("companies", ""),
            "vendors":            orig.get("vendors", ""),
            "google_also_rising": google_also_rising,
            "google_change_pct":  google_change_pct,
            "is_minor":           is_minor,
        }

    # 상위 8개 (change_pct >= 20%)
    significant = [
        _build_item(row, False)
        for _, row in naver_cand[naver_cand["change_pct"] >= 20.0].head(8).iterrows()
    ]

    # 3개 미만이면 상위 3개로 채움 (is_minor=True)
    if len(significant) < 3:
        selected_names = {i["group_name"] for i in significant}
        for _, row in naver_cand.head(10).iterrows():
            if row["group_name"] in selected_names:
                continue
            significant.append(_build_item(row, True))
            selected_names.add(row["group_name"])
            if len(significant) >= 3:
                break

    summary = {
        "generated_at": datetime.now().isoformat(),
        "items": significant,
    }
    SUMMARY_JSON.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"  [summary] {len(significant)}개 항목 저장")


# ── 메인 ──────────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("  브리핑 키워드 트렌드 수집 v2")
    print("=" * 60)

    if not KEYWORDS_CSV.exists():
        print(f"❌ {KEYWORDS_CSV} 없음")
        sys.exit(1)

    keyword_rows = _load_keywords()
    _ensure_trends_csv()

    backfill = _needs_backfill()
    if backfill:
        days_naver   = BACKFILL_DAYS
        months_google = 3
        print(f"  → 백필 모드: 네이버 {days_naver}일 / 구글 {months_google}개월")
    else:
        days_naver   = DAILY_DAYS
        months_google = 1
        print(f"  → 일일 모드: 네이버 {days_naver}일 창 재요청 / 구글 {months_google}개월 창 재요청")

    # ── 네이버 ─────────────────────────────────────────────────────────────
    naver_rows, naver_failed = collect_naver(keyword_rows, days_back=days_naver)
    if naver_rows:
        end_dt   = datetime.today()
        start_dt = end_dt - timedelta(days=days_naver)
        saved_n  = _upsert_rows(
            naver_rows,
            start_dt.strftime("%Y-%m-%d"),
            end_dt.strftime("%Y-%m-%d"),
        )
        ok_n  = sum(1 for r in naver_rows if r.get("fetch_status") == "ok")
        err_n = len(naver_rows) - ok_n
        print(f"  ✅ 네이버 저장 {ok_n}행  /  오류 {err_n}행")
    if naver_failed:
        print(f"  ⚠️  네이버 실패 목록: {naver_failed}")

    # ── 구글 ───────────────────────────────────────────────────────────────
    google_rows, google_failed = collect_google(keyword_rows, months_back=months_google)
    if google_rows:
        end_dt   = datetime.today()
        start_dt = end_dt - timedelta(days=months_google * 30)
        saved_g  = _upsert_rows(
            google_rows,
            start_dt.strftime("%Y-%m-%d"),
            end_dt.strftime("%Y-%m-%d"),
        )
        ok_g  = sum(1 for r in google_rows if r.get("fetch_status") == "ok")
        err_g = len(google_rows) - ok_g
        print(f"  ✅ 구글 저장 {ok_g}행  /  오류 {err_g}행")
    if google_failed:
        print(f"  ⚠️  구글 실패 목록: {google_failed}")

    # ── 요약 JSON ──────────────────────────────────────────────────────────
    build_summary()

    print("=" * 60)
    print("  완료")
    print("=" * 60)


if __name__ == "__main__":
    main()
