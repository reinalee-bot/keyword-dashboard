"""업계·벤더 동향 목록을 간결한 기사 카드로 표시한다."""
from html import escape
from urllib.parse import urlsplit

import streamlit as st


_GRID_STYLE = """
<style>
.pr-list { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:0.85rem; }
.pr-list article {
    min-width:0; display:flex; flex-direction:column; gap:0.48rem;
    padding:1rem; border:1px solid #b6c8d0; border-radius:0.8rem;
    color:inherit;
}
.pr-list .pr-kind { color:inherit; font-size:0.77rem; font-weight:720; }
.pr-list .pr-title {
    font-size:1.04rem; font-weight:730; line-height:1.38; overflow-wrap:anywhere;
}
.pr-list .pr-title a { color:inherit; text-decoration-thickness:0.06em; text-underline-offset:0.18em; }
.pr-list .pr-meta { opacity:0.83; font-size:0.76rem; }
.pr-list .pr-reason { font-size:0.88rem; margin:0 0 0.32rem; }
.pr-list .pr-evidence { font-size:0.8rem; margin:0 0 0.45rem; }
.pr-list details { margin-top:auto; border-top:1px solid #b6c8d0; padding-top:0.42rem; font-size:0.8rem; }
.pr-list summary { cursor:pointer; font-weight:650; }
.pr-list details p { margin:0.4rem 0 0; }
@media (max-width:960px) { .pr-list { grid-template-columns:repeat(2,minmax(0,1fr)); } }
@media (max-width:580px) { .pr-list { grid-template-columns:minmax(0,1fr); } }
</style>
"""


def _article_card(pick):
    meta = " · ".join(
        pick[key] for key in ("vendor", "company", "media_name", "pub_date", "stage") if pick[key]
    )
    title = escape(pick["title"])
    url = pick["url"]
    try:
        parsed = urlsplit(url)
        if parsed.scheme in {"https", "http"} and parsed.netloc:
            title = f'<a href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{title}</a>'
    except ValueError:
        pass
    action_label = "우리 팀이 준비할 자료" if pick["section"] == "reference" else "우리가 확인할 점"
    return (
        f'<article><div class="pr-kind">{escape(pick["kind"])}</div>'
        f'<div class="pr-title">{title}</div>'
        f'<div class="pr-meta">{escape(meta)}</div>'
        f'<p class="pr-reason">{escape(pick["reason"])}</p>'
        f'<p class="pr-evidence"><b>기사 근거</b> <small>({escape(pick["evidence_source"])})</small> '
        f'{escape(pick["evidence"])}</p>'
        f'<details><summary>활용 방법 보기</summary>'
        f'<p><b>{action_label}</b> {escape(pick["action"])}</p></details></article>'
    )


def render_pr_brief(picks, *, view):
    if not picks:
        st.info(f"이번 수집분에는 추천 기준을 충족한 {view} 기사가 없습니다.")
        return

    cards = "".join(_article_card(pick) for pick in picks)
    st.html(f'{_GRID_STYLE}<section class="pr-list" aria-label="{escape(view, quote=True)}">{cards}</section>')
