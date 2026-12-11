"""업계·벤더 동향 목록을 간결한 기사 카드로 표시한다."""
from html import escape
from urllib.parse import urlsplit

import streamlit as st


_LIST_STYLE = """
<style>
.pr-list { max-width:66rem; color:inherit; }
.pr-list article { padding:1rem 0; border-bottom:1px solid color-mix(in srgb,currentColor 18%,transparent); }
.pr-list article:first-child { border-top:1px solid color-mix(in srgb,currentColor 18%,transparent); }
.pr-list .pr-kicker {
    display:flex; align-items:baseline; justify-content:space-between; flex-wrap:wrap; gap:0.28rem 0.9rem;
}
.pr-list .pr-kind { font-size:0.83rem; font-weight:700; }
.pr-list .pr-title {
    padding:0; margin:0.27rem 0 0.5rem; font-size:1.16rem; font-weight:720;
    line-height:1.45; letter-spacing:-0.018em; overflow-wrap:anywhere;
}
.pr-list .pr-title a { color:inherit; text-decoration:none; }
.pr-list .pr-title a:hover { text-decoration:underline; text-underline-offset:0.18em; }
.pr-list .pr-meta { opacity:0.83; font-size:0.82rem; }
.pr-list p { font-size:0.92rem; margin:0.28rem 0; line-height:1.58; overflow-wrap:anywhere; }
.pr-list b { font-weight:700; margin-right:0.38em; }
.pr-list details { margin-top:0.52rem; font-size:0.84rem; }
.pr-list summary { cursor:pointer; font-weight:640; }
.pr-list .pr-archived { padding:0.72rem 0; }
.pr-list .pr-archived .pr-title { margin-bottom:0; font-size:1.02rem; }
@media (max-width:520px) {
    .pr-list .pr-title { font-size:1.05rem; }
    .pr-list .pr-kicker { display:block; }
    .pr-list .pr-meta { margin-left:0.5rem; }
}
</style>
"""

_SCOPE_BY_KIND = {
    "시장 경쟁": "기사에서 비교한 기업·제품과 업무 범위",
    "업무 방식 변화": "기사에서 확인한 서비스와 업무 활용 범위",
    "이용·수요 지표": "기사에 나온 조사 기간·기기·플랫폼의 집계",
    "정책·규제": "기사에 나온 적용 대상과 제도 진행 단계",
    "시장 진출 전략": "보도에 나온 기업의 해당 시장 전략",
    "벤더 실적": "해당 벤더의 보고 기간과 실적·전망",
    "비판·쟁점": "보도에서 확인한 영향 대상과 쟁점",
    "벤더 전략": "해당 벤더·파트너가 공개한 변화",
    "시장·운영 동향": "기사에 나온 시장 또는 운영 사례",
    "세미나·행사": "해당 행사 1건의 기사화 사례",
    "협약·계약": "해당 계약 1건과 참여사 역할",
    "도입·실증": "기사에 나온 현장과 도입·실증 범위",
    "현장 취재": "기자가 취재한 해당 현장과 시연",
    "기고·트렌드": "필자가 제시한 관점과 사례",
}


def _linked_title(title, url):
    title = escape(title)
    try:
        parsed = urlsplit(url)
        if parsed.scheme in {"https", "http"} and parsed.netloc:
            return f'<a href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{title}</a>'
    except ValueError:
        pass
    return title


def _article_card(pick):
    meta = " · ".join(
        pick[key] for key in ("vendor", "company", "media_name", "pub_date", "stage") if pick[key]
    )
    title = _linked_title(pick["title"], pick["url"])
    scope = _SCOPE_BY_KIND.get(pick["kind"], "해당 기사가 다룬 사례와 시점")
    action_label = "우리 팀이 준비할 자료" if pick["section"] == "reference" else "우리가 확인할 점"
    return (
        f'<article><div class="pr-kicker"><span class="pr-kind">{escape(pick["kind"])}</span>'
        f'<span class="pr-meta">{escape(meta)}</span></div>'
        f'<h3 class="pr-title">{title}</h3>'
        f'<p><b>왜 추천했나요?</b> {escape(pick["reason"])}</p>'
        f'<p><b>기사 근거</b> <small>({escape(pick["evidence_source"])})</small> '
        f'{escape(pick["evidence"])}</p>'
        f'<p><b>대표 범위</b> {escape(scope)}</p>'
        f'<details><summary>활용 방법 보기</summary>'
        f'<p><b>{action_label}</b> {escape(pick["action"])}</p></details></article>'
    )


def render_pr_brief(picks, *, view):
    with st.expander("추천 기준 보기"):
        st.write("한국시간 오늘 기사를 먼저 보여줍니다. 같은 날에는 SCK 업무와 연결되고 기사 속 근거가 구체적인 사례를 고릅니다.")
        st.write("업계 동향은 경쟁 구도, 업무 변화와 기사화 사례를 살핍니다. "
                 "벤더 동향은 실적, 제품 전략, 파트너와 고객에게 영향을 주는 변화를 봅니다.")
        st.write("유사 보도는 하나로 묶고, 벤더 동향은 같은 날짜에서 여러 벤더를 먼저 보여줍니다. "
                 "대표 범위는 기사로 확인할 수 있는 사례나 집계의 범위입니다.")
    if not picks:
        st.info(f"이번 수집분에는 추천 기준을 충족한 {view} 기사가 없습니다.")
        return

    cards = "".join(_article_card(pick) for pick in picks)
    st.html(f'{_LIST_STYLE}<section class="pr-list" aria-label="{escape(view, quote=True)}">{cards}</section>')


def _archive_article(article):
    topic = article.get("_brief_kind") or article.get("_monitoring_category", "")
    meta = " · ".join(filter(None, (article.get("media_name", ""), article.get("pub_datetime", ""))))
    title = _linked_title(article["title"], article["url"])
    return (
        f'<article class="pr-archived"><div class="pr-kicker"><span class="pr-kind">{escape(topic)}</span>'
        f'<span class="pr-meta">{escape(meta)}</span></div><h3 class="pr-title">{title}</h3></article>'
    )


def render_monitoring_archive(articles):
    if not articles:
        st.info("이 날짜와 조건에 해당하는 조회 결과가 없습니다.")
        return
    rows = "".join(_archive_article(article) for article in articles)
    st.html(f'{_LIST_STYLE}<section class="pr-list" aria-label="최근 3일 기사">{rows}</section>')
