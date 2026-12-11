"""추천 기사 카드 화면."""
from html import escape
from urllib.parse import urlsplit

import streamlit as st


def render_pr_brief(picks, *, reference):
    if not picks:
        message = (
            "이번 수집분에서 공유 기준을 충족한 PR 참고 기사를 찾지 못했습니다."
            if reference else "이번 수집분에서 근거가 구체적인 업계·벤더 동향을 찾지 못했습니다."
        )
        st.info(message)
        return

    action_label = "우리 팀이 준비할 자료" if reference else "우리가 확인할 점"
    for pick in picks:
        meta = " · ".join(
            pick[key] for key in ("kind", "company", "vendor", "media_name", "pub_date", "stage")
            if pick[key]
        )
        title = escape(pick["title"])
        url = pick["url"]
        try:
            parsed = urlsplit(url)
            if parsed.scheme in {"https", "http"} and parsed.netloc:
                title = f'<a href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{title}</a>'
        except ValueError:
            pass
        with st.container(border=True):
            st.markdown(
                f"<div style='font-size:0.82rem;color:#536477'>{escape(meta)}</div>"
                f"<div style='font-size:1.06rem;font-weight:700;margin:0.28rem 0 0.5rem'>{title}</div>"
                f"<div style='margin-bottom:0.25rem'><b>기사 근거</b> "
                f"<small>({escape(pick['evidence_source'])})</small> {escape(pick['evidence'])}</div>"
                f"<div style='margin-bottom:0.25rem'><b>SCK에서 볼 이유</b> {escape(pick['reason'])}</div>"
                f"<div><b>{action_label}</b> {escape(pick['action'])}</div>",
                unsafe_allow_html=True,
            )
