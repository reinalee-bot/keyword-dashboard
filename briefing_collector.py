"""
브리핑용 검색 트렌드 수집기
- data/briefing_keywords.csv  → 수집 목록 (status != '제외')
- data/briefing_trends.csv    → 수집 결과 누적
- data/trends_summary.json    → 화면용 요약 (상위 급등 키워드)

첫 실행(backfill): briefing_trends.csv 없음 → 90일치 일괄 수집
이후 실행(daily): 최근 1~2일치만 추가

주의:
- 네이버 데이터랩 : 주제어 묶음 최대 5개 / 요청 · 요청 사이 1초 대기
- 구글 트렌드 (pytrends, geo=KR): google_term 하나씩 · 429 → 60초 쉬고 최대 3회 재시도
- 각 묶음의 기준(100)이 다르므로 단어 간 절댓값 비교 금지
  → 각 묶음은 자기 직전 7일 평균과만 비교(change_pct)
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
BATCH_SIZE      = 5    # 네이버 최대 5개 주제어 / 요청
NAVER_SLEEP     = 1.0  # 네이버 요청 사이 대기(초)
GOOGLE_SLEEP    = 1.0  # 구글 배치 사이 대기(초)
GOOGLE_RETRY_SLEEP = 60   # 429 발생 시 대기(초)
GOOGLE_MAX_RETRY   = 3    # 최대 재시도 횟수
BACKFILL_DAYS      = 90   # 첫 실행 시 채울 기간

TREND_COLS = [
    "collected_at", "date_basis", "source",
    "layer", "group_name", "priority",
    "value", "avg7", "change_pct",
    "is_zero", "fetch_status",
]


# ── CSV 헬퍼 ──────────────────────────────────────────────────────────────────

def _load_keywords() -> list[dict]:
    rows = []
    with open(KEYWORDS_CSV, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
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


def _save_new_rows(new_rows: list[dict]):
    """기존 데이터에 중복 없이 추가 저장."""
    df_old = _load_trends()
    df_new = pd.DataFrame(new_rows, columns=TREND_COLS)

    if df_old.empty:
        combined = df_new
    else:
        key_cols = ["date_basis", "source", "group_name"]
        existing_keys = set(zip(df_old["date_basis"], df_old["source"], df_old["group_name"]))
        df_new_filtered = df_new[
            ~df_new.apply(lambda r: (r["date_basis"], r["source"], r["group_name"]) in existing_keys, axis=1)
        ]
        combined = pd.concat([df_old, df_new_filtered], ignore_index=True)

    combined.to_csv(TRENDS_CSV, index=False, encoding="utf-8-sig")
    return len(df_new)


def _needs_backfill() -> bool:
    """briefing_trends.csv가 없거나 비어 있으면 백필 필요."""
    if not TRENDS_CSV.exists():
        return True
    df = _load_trends()
    return df.empty


# ── avg7 · change_pct 계산 ────────────────────────────────────────────────────

def _compute_stats(group_name: str, source: str, date_basis: str, value: float) -> tuple:
    """
    value : 당일 수집 값
    avg7  : date_basis 기준 최근 7일 평균 (기존 저장 데이터 활용)
    change_pct : (value - avg7) / avg7 * 100  (avg7==0 이면 None)
    """
    df = _load_trends()
    if df.empty:
        return None, None

    mask = (df["group_name"] == group_name) & (df["source"] == source)
    sub = df[mask].copy()
    if sub.empty:
        return None, None

    sub["date_basis"] = pd.to_datetime(sub["date_basis"], errors="coerce")
    target_dt = pd.to_datetime(date_basis)
    window = sub[(sub["date_basis"] >= target_dt - timedelta(days=7)) & (sub["date_basis"] < target_dt)]

    if window.empty:
        return None, None

    avg7 = pd.to_numeric(window["value"], errors="coerce").mean()
    if pd.isna(avg7) or avg7 == 0:
        return float(avg7) if not pd.isna(avg7) else None, None

    change_pct = (value - avg7) / avg7 * 100
    return round(float(avg7), 2), round(float(change_pct), 2)


# ── 네이버 데이터랩 ────────────────────────────────────────────────────────────

def _naver_kw_group(row: dict) -> dict:
    """CSV 한 행 → 네이버 keywordGroup 형식."""
    synonyms = [kw.strip() for kw in row["keywords"].split("|") if kw.strip()]
    return {"groupName": row["group_name"], "keywords": synonyms}


def _naver_fetch_batch(keyword_rows: list[dict], start_date: str, end_date: str) -> list:
    """네이버 데이터랩 API 단일 요청 (최대 5 주제어)."""
    if not CLIENT_ID or not CLIENT_SECRET:
        raise RuntimeError("NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 환경 변수 없음")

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
        raise RuntimeError(f"HTTP {resp.status_code}")

    return resp.json().get("results", [])


def collect_naver(keyword_rows: list[dict], days_back: int = 2) -> list[dict]:
    """
    keyword_rows : briefing_keywords.csv 의 활성 행 목록 (status=수집)
    days_back    : 수집 기간 (백필 시 90, 일반 시 2)
    반환          : TREND_COLS 맞는 dict 목록
    """
    if not CLIENT_ID or not CLIENT_SECRET:
        print("  ❌ NAVER API 키 없음 — 네이버 수집 건너뜀")
        return []

    end_dt   = datetime.today()
    start_dt = end_dt - timedelta(days=days_back)
    start_str = start_dt.strftime("%Y-%m-%d")
    end_str   = end_dt.strftime("%Y-%m-%d")
    now_str   = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"  [네이버] 기간 {start_str} ~ {end_str}  /  {len(keyword_rows)}개 주제어")

    # group_name → row 맵 (avg7·change_pct 계산에 필요)
    row_map = {r["group_name"]: r for r in keyword_rows}
    all_records: list[dict] = []

    for i in range(0, len(keyword_rows), BATCH_SIZE):
        batch = keyword_rows[i : i + BATCH_SIZE]
        try:
            results = _naver_fetch_batch(batch, start_str, end_str)
        except RuntimeError as e:
            print(f"  ⚠️  네이버 배치 {i//BATCH_SIZE+1} 실패: {e}")
            # 실패한 묶음 → fetch_status=error 로 기록
            for row in batch:
                all_records.append({
                    "collected_at": now_str,
                    "date_basis":   end_str,
                    "source":       "naver",
                    "layer":        row["layer"],
                    "group_name":   row["group_name"],
                    "priority":     row["priority"],
                    "value":        "",
                    "avg7":         "",
                    "change_pct":   "",
                    "is_zero":      "",
                    "fetch_status": f"error: {str(e)[:80]}",
                })
            if i + BATCH_SIZE < len(keyword_rows):
                time.sleep(NAVER_SLEEP)
            continue

        for result in results:
            group_name = result.get("title", "")
            orig_row   = row_map.get(group_name, {})
            for pt in result.get("data", []):
                date_str = pt.get("period", "")[:10]
                val      = float(pt.get("ratio", 0))
                avg7, change_pct = _compute_stats(group_name, "naver", date_str, val)
                all_records.append({
                    "collected_at": now_str,
                    "date_basis":   date_str,
                    "source":       "naver",
                    "layer":        orig_row.get("layer", ""),
                    "group_name":   group_name,
                    "priority":     orig_row.get("priority", ""),
                    "value":        val,
                    "avg7":         avg7 if avg7 is not None else "",
                    "change_pct":   change_pct if change_pct is not None else "",
                    "is_zero":      "true" if val == 0 else "false",
                    "fetch_status": "ok",
                })

        if i + BATCH_SIZE < len(keyword_rows):
            time.sleep(NAVER_SLEEP)

    return all_records


# ── 구글 트렌드 ───────────────────────────────────────────────────────────────

def _google_fetch_batch_with_retry(terms: list[str], timeframe: str) -> pd.DataFrame:
    """
    pytrends 배치 요청, 429 시 60초 대기 후 최대 3회 재시도.
    실패 시 빈 DataFrame 반환.
    """
    try:
        from pytrends.request import TrendReq
    except ImportError:
        raise RuntimeError("pytrends 미설치 — pip install pytrends")

    pytrends = TrendReq(hl="ko-KR", tz=540, timeout=(10, 30), retries=2, backoff_factor=0.5)
    last_exc = None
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
            if "429" in msg or "Too Many Requests" in msg.lower():
                if attempt < GOOGLE_MAX_RETRY:
                    print(f"  ⚠️  구글 429 — {GOOGLE_RETRY_SLEEP}초 대기 후 재시도 ({attempt+1}/{GOOGLE_MAX_RETRY})")
                    time.sleep(GOOGLE_RETRY_SLEEP)
                else:
                    print(f"  ❌ 구글 429 최대 재시도 초과 — 묶음 건너뜀")
                    return pd.DataFrame()
            else:
                print(f"  ⚠️  구글 오류 ({attempt+1}/{GOOGLE_MAX_RETRY+1}): {msg[:60]}")
                if attempt < GOOGLE_MAX_RETRY:
                    time.sleep(5)
                else:
                    return pd.DataFrame()
    return pd.DataFrame()


def collect_google(keyword_rows: list[dict], months_back: int = 3) -> list[dict]:
    """
    google_term 이 있는 행만 수집. 비어 있으면 건너뜀.
    """
    google_rows = [r for r in keyword_rows if r.get("google_term", "").strip()]
    if not google_rows:
        print("  [구글] google_term 있는 항목 없음 — 건너뜀")
        return []

    # google_term → row 맵
    term_to_row = {r["google_term"].strip(): r for r in google_rows}
    terms = list(term_to_row.keys())
    timeframe = f"today {months_back}-m"
    now_str   = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"  [구글] {len(terms)}개 google_term  /  timeframe={timeframe}")

    all_records: list[dict] = []
    failed_terms: list[str] = []

    for i in range(0, len(terms), BATCH_SIZE):
        batch = terms[i : i + BATCH_SIZE]
        df = _google_fetch_batch_with_retry(batch, timeframe)

        if df.empty:
            failed_terms.extend(batch)
            # 실패 기록
            for term in batch:
                orig_row = term_to_row[term]
                all_records.append({
                    "collected_at": now_str,
                    "date_basis":   datetime.today().strftime("%Y-%m-%d"),
                    "source":       "google",
                    "layer":        orig_row.get("layer", ""),
                    "group_name":   orig_row.get("group_name", ""),
                    "priority":     orig_row.get("priority", ""),
                    "value":        "",
                    "avg7":         "",
                    "change_pct":   "",
                    "is_zero":      "",
                    "fetch_status": "error: 구글 응답 없음 (내일 재시도)",
                })
        else:
            for term in batch:
                if term not in df.columns:
                    continue
                orig_row = term_to_row[term]
                for date_idx, val in df[term].items():
                    date_str = date_idx.strftime("%Y-%m-%d")
                    val_f    = float(val)
                    avg7, change_pct = _compute_stats(orig_row["group_name"], "google", date_str, val_f)
                    all_records.append({
                        "collected_at": now_str,
                        "date_basis":   date_str,
                        "source":       "google",
                        "layer":        orig_row.get("layer", ""),
                        "group_name":   orig_row.get("group_name", ""),
                        "priority":     orig_row.get("priority", ""),
                        "value":        val_f,
                        "avg7":         avg7 if avg7 is not None else "",
                        "change_pct":   change_pct if change_pct is not None else "",
                        "is_zero":      "true" if val_f == 0 else "false",
                        "fetch_status": "ok",
                    })

        if i + BATCH_SIZE < len(terms):
            time.sleep(GOOGLE_SLEEP)

    if failed_terms:
        print(f"  ⚠️  구글 실패 항목 {len(failed_terms)}개: {', '.join(failed_terms[:5])}")

    return all_records


# ── trends_summary.json 생성 ───────────────────────────────────────────────────

def build_summary():
    """
    briefing_trends.csv 의 최신 데이터로 trends_summary.json 갱신.
    - priority='비교' (PILOT 비교 전용) 제외
    - change_pct >= +20% 상위 최대 8개
    - 3개 미만이면 상위 3개를 is_minor=true 로 채움
    - date_basis 항상 포함
    """
    df = _load_trends()
    if df.empty:
        SUMMARY_JSON.write_text(
            json.dumps({"generated_at": datetime.now().isoformat(), "items": [], "note": "데이터 없음"}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print("  [summary] 데이터 없음 → 빈 JSON 저장")
        return

    # priority='비교' 제외
    df = df[df["priority"].str.strip() != "비교"].copy()
    df["value"]      = pd.to_numeric(df["value"],      errors="coerce")
    df["change_pct"] = pd.to_numeric(df["change_pct"], errors="coerce")
    df["date_basis"] = pd.to_datetime(df["date_basis"], errors="coerce")

    # 각 group_name + source 의 가장 최근 행만 사용
    latest = (
        df.dropna(subset=["date_basis"])
          .sort_values("date_basis", ascending=False)
          .drop_duplicates(subset=["group_name", "source"])
    )

    # keywords.csv 에서 companies·vendors 연결용 맵 로드
    kw_map: dict[str, dict] = {}
    if KEYWORDS_CSV.exists():
        with open(KEYWORDS_CSV, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                kw_map[row["group_name"]] = row

    items = []
    for _, row in latest.dropna(subset=["change_pct"]).iterrows():
        orig = kw_map.get(row["group_name"], {})
        items.append({
            "group_name":  row["group_name"],
            "source":      row["source"],
            "change_pct":  round(float(row["change_pct"]), 2),
            "date_basis":  row["date_basis"].strftime("%Y-%m-%d"),
            "layer":       row.get("layer", orig.get("layer", "")),
            "companies":   orig.get("companies", ""),
            "vendors":     orig.get("vendors", ""),
            "is_minor":    False,
        })

    items.sort(key=lambda x: x["change_pct"], reverse=True)

    # 20% 이상 상위 8개
    significant = [i for i in items if i["change_pct"] >= 20.0][:8]

    # 3개 미만 → 상위 3개로 채우기 (is_minor=true)
    if len(significant) < 3:
        for item in items[:3]:
            if item not in significant:
                item = dict(item)  # copy
                item["is_minor"] = True
                significant.append(item)
        significant = significant[:3]

    # 연휴 등 date_basis 없는 경우에도 항목별 date_basis 가 있으므로 별도 처리 불필요

    summary = {
        "generated_at": datetime.now().isoformat(),
        "items": significant,
    }
    SUMMARY_JSON.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"  [summary] {len(significant)}개 항목 저장 → {SUMMARY_JSON.name}")


# ── 메인 ──────────────────────────────────────────────────────────────────────

def main():
    print("=" * 55)
    print("  브리핑 키워드 트렌드 수집")
    print("=" * 55)

    if not KEYWORDS_CSV.exists():
        print(f"❌ {KEYWORDS_CSV} 파일 없음 — 중단")
        sys.exit(1)

    keyword_rows = _load_keywords()
    # status='제외' 는 이미 CSV 에서 제거돼 있지만, 한 번 더 걸러 안전하게 처리
    keyword_rows = [r for r in keyword_rows if r.get("status", "").strip() != "제외"]

    backfill = _needs_backfill()
    days_naver  = BACKFILL_DAYS if backfill else 2
    months_google = 3 if backfill else 1
    if backfill:
        print(f"  → 첫 실행(백필): 네이버 {days_naver}일 / 구글 {months_google}개월 전체 수집")
    else:
        print(f"  → 일일 수집: 네이버 {days_naver}일 / 구글 {months_google}개월")

    _ensure_trends_csv()

    # 네이버 수집
    naver_records = collect_naver(keyword_rows, days_back=days_naver)
    if naver_records:
        n = _save_new_rows(naver_records)
        ok  = sum(1 for r in naver_records if r.get("fetch_status") == "ok")
        err = len(naver_records) - ok
        print(f"  ✅ 네이버 {ok}건 저장  /  오류 {err}건")

    # 구글 수집
    google_records = collect_google(keyword_rows, months_back=months_google)
    if google_records:
        n = _save_new_rows(google_records)
        ok  = sum(1 for r in google_records if r.get("fetch_status") == "ok")
        err = len(google_records) - ok
        print(f"  ✅ 구글 {ok}건 저장  /  오류 {err}건")

    # 요약 JSON 생성
    build_summary()

    print("=" * 55)
    print("  브리핑 키워드 수집 완료")
    print("=" * 55)


if __name__ == "__main__":
    main()
