"""
브리핑 키워드(시범) 탭 컴포넌트
- data/briefing_trends.csv  : 수집 결과
- data/trends_summary.json  : 급등 요약
- data/briefing_keywords.csv: 수집 목록 (pilot_pair 등)
"""

import json
import os
from pathlib import Path

import pandas as pd
import streamlit as st

BASE_DIR        = Path(__file__).resolve().parent
KEYWORDS_CSV    = BASE_DIR / "data" / "briefing_keywords.csv"
TRENDS_CSV      = BASE_DIR / "data" / "briefing_trends.csv"
SUMMARY_JSON    = BASE_DIR / "data" / "trends_summary.json"

_RED_BG   = "background-color:#FEE2E2;color:#991B1B"
_GRAY_BG  = "background-color:#F1F5F9;color:#64748B"
_GREEN_BG = "background-color:#D1FAE5;color:#065F46"


# ── 데이터 로드 ────────────────────────────────────────────────────────────────

@st.cache_data(ttl=300)
def _load_trends() -> pd.DataFrame:
    if not TRENDS_CSV.exists():
        return pd.DataFrame()
    df = pd.read_csv(TRENDS_CSV, dtype=str)
    if df.empty:
        return df
    df["value"]        = pd.to_numeric(df["value"],        errors="coerce")
    df["change_pct"]   = pd.to_numeric(df["change_pct"],   errors="coerce")
    df["date_basis"]   = pd.to_datetime(df["date_basis"],  errors="coerce")
    df["collected_at"] = pd.to_datetime(df["collected_at"], errors="coerce")
    return df


@st.cache_data(ttl=300)
def _load_keywords() -> pd.DataFrame:
    if not KEYWORDS_CSV.exists():
        return pd.DataFrame()
    return pd.read_csv(KEYWORDS_CSV, dtype=str)


@st.cache_data(ttl=300)
def _load_summary() -> dict:
    if not SUMMARY_JSON.exists():
        return {}
    with open(SUMMARY_JSON, encoding="utf-8") as f:
        return json.load(f)


# ── 렌더 함수 ──────────────────────────────────────────────────────────────────

def render():
    st.markdown("### 브리핑 키워드 (시범)")
    st.caption(
        "data/briefing_keywords.csv 에 등록된 주제어의 트렌드 수집 현황입니다. "
        "GitHub Actions 가 매일 자동 갱신합니다."
    )

    df      = _load_trends()
    kw_df   = _load_keywords()
    summary = _load_summary()

    # ── 데이터 없음 안내 ─────────────────────────────────────────────────────
    if df.empty:
        st.info(
            "아직 수집된 데이터가 없습니다. "
            "GitHub Actions 첫 실행 후 이 탭을 다시 확인해주세요."
        )
        _show_summary_placeholder(summary)
        return

    # ── 1. 주제어별 수집 현황 표 ──────────────────────────────────────────────
    st.markdown("#### 주제어별 수집 현황")
    _show_collection_stats(df)

    st.divider()

    # ── 2. PILOT 짝 비교 표 ───────────────────────────────────────────────────
    if not kw_df.empty and "pilot_pair" in kw_df.columns:
        pilot_pairs = kw_df[kw_df["pilot_pair"].str.strip().astype(bool)]
        if not pilot_pairs.empty:
            st.markdown("#### PILOT 짝 비교")
            st.caption("PILOT layer 비교어와 메인 주제어를 나란히 표시합니다.")
            _show_pilot_pairs(df, pilot_pairs)
            st.divider()

    # ── 3. trends_summary.json 미리보기 ──────────────────────────────────────
    st.markdown("#### 급등 키워드 요약 (trends_summary.json)")
    _show_summary(summary)


def _show_collection_stats(df: pd.DataFrame):
    """주제어별 수집 일수, 0/결측 일수, 7일 평균, 최대 증감률."""
    if df.empty:
        return

    # priority='비교' 포함 모두 표시 (비교용 주제어도 수집 현황 확인 대상)
    groups = df.groupby(["group_name", "source"], sort=False)
    rows = []

    for (group_name, source), grp in groups:
        total_days   = grp["date_basis"].nunique()
        ok_grp       = grp[grp["fetch_status"] == "ok"]
        zero_days    = int((ok_grp["value"] == 0).sum()) + int(ok_grp["value"].isna().sum())
        avg7         = ok_grp.nlargest(7, "date_basis")["value"].mean()
        max_change   = grp["change_pct"].max()
        high_missing = (zero_days / total_days >= 0.5) if total_days > 0 else False

        rows.append({
            "주제어":      group_name,
            "출처":        "네이버" if source == "naver" else "구글",
            "수집일 수":   total_days,
            "0·결측 일":   zero_days,
            "7일 평균":    round(float(avg7), 1) if pd.notna(avg7) else "—",
            "최대 증감률(%)": round(float(max_change), 1) if pd.notna(max_change) else "—",
            "_high_missing": high_missing,
        })

    if not rows:
        st.info("표시할 데이터가 없습니다.")
        return

    display_df = pd.DataFrame(rows)
    flag_col   = "_high_missing"

    def _style_row(row):
        if row[flag_col]:
            return [_RED_BG] * len(row)
        return [""] * len(row)

    styled = (
        display_df.drop(columns=[flag_col])
        .style
        .apply(_style_row, axis=1, subset=pd.IndexSlice[:, :])
    )
    st.dataframe(styled, use_container_width=True, hide_index=True)
    st.caption("🔴 빨간 행: 0·결측 비율 50% 이상 (수집 품질 점검 필요)")


def _show_pilot_pairs(df: pd.DataFrame, pilot_pairs: pd.DataFrame):
    """PILOT 비교 짝을 나란히 표시."""
    shown_pairs = set()

    for _, pilot_row in pilot_pairs.iterrows():
        main_name   = pilot_row["pilot_pair"].strip()
        pilot_name  = pilot_row["group_name"].strip()
        pair_key    = tuple(sorted([main_name, pilot_name]))

        if pair_key in shown_pairs:
            continue
        shown_pairs.add(pair_key)

        col1, col2 = st.columns(2)
        for col, name, label in [
            (col1, main_name,  f"주제어: {main_name}"),
            (col2, pilot_name, f"비교어: {pilot_name}"),
        ]:
            with col:
                sub = df[df["group_name"] == name].copy()
                if sub.empty:
                    st.markdown(f"**{label}**")
                    st.caption("데이터 없음")
                    continue

                latest = sub.sort_values("date_basis", ascending=False).head(1)
                val     = latest["value"].values[0]
                chg     = latest["change_pct"].values[0]
                date_b  = latest["date_basis"].values[0]
                date_s  = pd.Timestamp(date_b).strftime("%Y-%m-%d") if pd.notna(date_b) else "—"

                chg_str = f"{chg:+.1f}%" if pd.notna(chg) else "—"
                val_str = f"{val:.1f}" if pd.notna(val) else "—"
                color   = "#DC2626" if (pd.notna(chg) and chg >= 20) else "#64748B"

                st.markdown(f"**{label}**")
                st.markdown(
                    f"<span style='font-size:1.1em'>최근값 {val_str} "
                    f"<span style='color:{color};font-weight:700'>{chg_str}</span> "
                    f"<span style='font-size:0.8em;color:#94A3B8'>({date_s})</span></span>",
                    unsafe_allow_html=True,
                )

                # 간단한 추이 (최근 14일)
                recent = sub.sort_values("date_basis", ascending=True).tail(14)
                ok_recent = recent[recent["fetch_status"] == "ok"]
                if len(ok_recent) >= 3:
                    st.line_chart(
                        ok_recent.set_index("date_basis")["value"].rename(name),
                        height=100,
                        use_container_width=True,
                    )
                else:
                    st.caption("추이 차트 표시에 필요한 데이터가 부족합니다 (3일 이상 필요)")


def _show_summary(summary: dict):
    """trends_summary.json 내용 미리보기."""
    if not summary:
        st.info("trends_summary.json 아직 생성되지 않았습니다.")
        return

    generated_at = summary.get("generated_at", "")
    items        = summary.get("items", [])

    if generated_at:
        st.caption(f"마지막 갱신: {generated_at[:19].replace('T', ' ')}")

    if not items:
        st.info("급등 항목이 없습니다.")
        return

    rows = []
    for item in items:
        badge = " 🔸" if item.get("is_minor") else ""
        g_flag = " ▲구글도" if item.get("google_also_rising") else ""
        g_pct  = item.get("google_change_pct")
        g_str  = f" ({g_pct:+.1f}%)" if g_pct is not None else ""
        rows.append({
            "주제어":        item.get("group_name", "") + badge,
            "증감률(%)":     item.get("change_pct", ""),
            "최근값":        item.get("latest_value", ""),
            "avg7":          item.get("avg7", ""),
            "0인날(최근7)":  item.get("zero_days_7", ""),
            "구글":          g_flag + g_str,
            "기준일":        item.get("date_basis", ""),
            "Layer":         item.get("layer", ""),
            "관련사":        item.get("companies", ""),
            "벤더":          item.get("vendors", ""),
        })

    display_df = pd.DataFrame(rows)

    def _color_change(val):
        try:
            v = float(val)
            if v >= 50:
                return "color:#DC2626;font-weight:700"
            if v >= 20:
                return "color:#D97706;font-weight:700"
        except (ValueError, TypeError):
            pass
        return ""

    styled = display_df.style.map(_color_change, subset=["증감률(%)"])
    st.dataframe(styled, use_container_width=True, hide_index=True)
    st.caption("🔸 is_minor=True: 20% 미만이지만 상위 3개 채움 · ▲구글도: 같은 묶음 구글 +10% 이상")


def _show_summary_placeholder(summary: dict):
    """데이터가 없어도 summary JSON은 표시."""
    if summary:
        st.markdown("#### 급등 키워드 요약 (trends_summary.json)")
        _show_summary(summary)
