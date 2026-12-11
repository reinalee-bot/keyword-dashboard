"""실제 기사 예시와 합성 경계 사례로 추천 동작을 확인한다."""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

import monitoring
from industry_trends import INDUSTRY_SEARCH_TERMS
from monitoring_tab_helpers import build_monitoring_archive, is_security_article

from pr_brief import BRIEF_LIMIT, KST, briefing_window, build_pr_brief
from scripts.compare_pr_brief import load_industry_sample, load_sample, restore_candidate
from vendor_watchlist import VENDOR_SEARCH_TERMS


REVIEW_TIME = datetime(2026, 12, 11, 10, tzinfo=KST)


def test_samples_go_to_the_right_views_with_supporting_excerpt():
    for row in load_sample():
        sample_day = datetime.fromisoformat(row["pub_date"]).replace(tzinfo=KST)
        result = build_pr_brief([row], as_of=sample_day)
        is_vendor = row["group"] == "vendor"
        expected = {
            "industry": (row["reference"] or row["insights"]) if not is_vendor else "",
            "vendor": (row["insights"] or row["reference"]) if is_vendor else "",
        }
        for view, kind in expected.items():
            if kind:
                top = result[view][0]
                assert top["kind"] == kind, (row["id"], view, top["kind"])
                source = row["description"] if top["evidence_source"] == "요약" else row["title"]
                assert top["evidence"].strip("…") in source
                assert top["action"]
            else:
                assert not result[view], (row["id"], view)


def test_saved_sample_keeps_recent_industry_examples_and_separates_vendors():
    briefing = build_pr_brief(load_sample(), as_of=REVIEW_TIME)
    industry = briefing["industry"]
    assert {"세미나·행사", "도입·실증", "시장·운영 동향"} <= {row["kind"] for row in industry}
    assert not any(row["vendor"] for row in industry)
    assert {"Adobe", "AhnLab", "Microsoft", "Pantone"} <= {row["vendor"] for row in briefing["vendor"]}
    assert all(row["pub_date"] >= "2026-12-10" for view in briefing.values() for row in view)


@pytest.mark.parametrize("count", [6, 8, 10])
@pytest.mark.parametrize("view", ["industry", "vendor"])
def test_each_view_displays_six_or_more_when_enough_articles_qualify(view, count):
    headlines = {
        "industry": [
            f"{company}, {topic} 실무 세미나 개최"
            for company, topic in zip(
                ["넥스트웍스", "다온아이티", "클라우드엣지", "보안랩", "키스톤",
                 "데이터브릿지", "그린플랫폼", "이노앱스", "엔컴솔루션", "온웨이브"],
                ["교육조달", "스마트공장", "마이그레이션", "개인정보", "의료지원",
                 "송금인증", "설계협업", "문서검색", "고객센터", "품질분석"],
            )
        ],
        "vendor": [
            f"{vendor}, {topic} 연간 매출 전망 공개"
            for vendor, topic in zip(
                ["Adobe", "Microsoft", "Autodesk", "안랩", "지란지교소프트",
                 "HackerOne", "Amplitude", "Proofpoint", "SailPoint", "Ivanti"],
                ["크리에이티브", "엔터프라이즈", "제조", "엔드포인트", "정보보호",
                 "보안검증", "디지털분석", "이메일보안", "권한관리", "IT운영"],
            )
        ],
    }
    description = (
        "행사에서 생성형 AI 기반 사업 확대 전략과 파트너 성공 사례를 공유했다."
        if view == "industry" else "기업 고객 부문의 구독 매출 전망을 공개했다."
    )
    rows = [
        {"title": title, "description": description, "url": f"https://example.com/{index}",
         "pub_date": "2026-12-11"}
        for index, title in enumerate(headlines[view][:count])
    ]
    result = build_pr_brief(rows, as_of=REVIEW_TIME)[view]
    assert len(result) == min(count, BRIEF_LIMIT)
    assert len({row["url"] for row in result}) == len(result)


def test_vendor_name_in_search_query_is_not_a_vendor_mention():
    row = {
        "title": "구글 클라우드, 기업용 제미나이 에이전트 출시",
        "description": "외부 AI 플랫폼과 연동되고 기업 고객을 대상으로 제공되는 제품이다.",
        "url": "https://example.com/unrelated-vendor",
        "_matched_queries": ["vendor/Adobe"],
        "pub_date": "2026-12-11",
    }
    assert not build_pr_brief([row], as_of=REVIEW_TIME)["vendor"]


def test_microsoft_article_goes_to_the_business_area_evidenced_by_title_and_summary():
    framework = {
        "title": "Microsoft, 파트너 프로그램 개편",
        "url": "https://example.com/microsoft-partners",
        "pub_date": "2026-12-11",
    }
    public = dict(framework, description="공공기관을 대상으로 한 파트너 교육과 기술 지원을 개편한다.")
    cloud = dict(framework, description="Azure 파트너 교육과 클라우드 운영 지원 범위를 확대한다.")
    assert build_pr_brief([public], as_of=REVIEW_TIME)["vendor"][0]["company"] == "SPK"
    assert build_pr_brief([cloud], as_of=REVIEW_TIME)["vendor"][0]["company"] == "S.Pin"


def test_same_url_is_shown_once_per_view():
    row = next(row for row in load_sample() if row["id"] == "mcp")
    briefing = build_pr_brief([row, dict(row)], as_of=datetime(2026, 11, 12, 10, tzinfo=KST))
    assert len(briefing["vendor"]) == 1
    assert briefing["vendor"][0]["stage"] == "시험·공개 단계"


def test_korean_calendar_cutoff_prefers_today_and_excludes_future_and_stale():
    start, now = briefing_window(REVIEW_TIME)
    timestamps = {
        "stale": start.astimezone(timezone.utc) - timedelta(seconds=1),
        "yesterday": start.astimezone(timezone.utc),
        "today": datetime(2026, 12, 10, 15, tzinfo=timezone.utc),
        "future": now + timedelta(minutes=1),
    }
    names = {"stale": "Adobe", "yesterday": "Autodesk", "today": "Microsoft", "future": "Proofpoint"}
    rows = [
        {
            "title": f"{names[key]}, 연간 매출 전망 발표",
            "description": "구독 매출 전망을 공개했다.",
            "url": f"https://example.com/{key}",
            "_dt": stamp,
        }
        for key, stamp in timestamps.items()
    ]
    result = build_pr_brief(rows, as_of=now)["vendor"]
    assert [row["url"].split("/")[-1] for row in result] == ["today", "yesterday"]
    assert [row["pub_date"] for row in result] == ["2026-12-11", "2026-12-10"]


def test_same_day_vendor_mix_shows_multiple_vendors_before_a_repeat():
    rows = [
        {"title": title, "description": body, "pub_date": "2026-12-11", "url": f"https://example.com/{index}"}
        for index, (title, body) in enumerate([
            ("Adobe, 구독료 인상에 일부 디자이너 반발", "구독료 인상으로 고객 부담이 커졌다."),
            ("어도비, 연간 매출 전망 발표", "사업부 매출과 구독 매출 전망을 공개했다."),
            ("팬톤, 올해의 컬러 발표", "신규 컬러를 활용한 디자인 트렌드를 소개했다."),
        ])
    ]
    result = build_pr_brief(rows, as_of=REVIEW_TIME)["vendor"]
    assert [row["vendor"] for row in result] == ["Adobe", "Pantone", "Adobe"]


def test_live_collection_searches_the_portfolio_and_keeps_korean_midnight_edge():
    start, now = briefing_window(REVIEW_TIME)
    new = {"title": "어제 자정 발행", "url": "https://example.com/new",
           "_dt": start.astimezone(timezone.utc)}
    old = {"title": "그제 밤 발행", "url": "https://example.com/old",
           "_dt": new["_dt"] - timedelta(seconds=1)}

    def fetch(**kwargs):
        return {"articles": [dict(new), dict(old)] if kwargs["keyword"] == "안랩" else []}

    with patch.object(monitoring, "fetch_articles_for_keyword", side_effect=fetch) as mocked:
        chosen = monitoring.fetch_daily_monitoring_candidates(
            start, now, media_config={}, _cfg={}, include_vendor_portfolio=True, exact_window=True,
        )
    assert {call.kwargs["keyword"] for call in mocked.call_args_list} == set(VENDOR_SEARCH_TERMS)
    assert all(call.kwargs["date_from"] == "2026-12-09" for call in mocked.call_args_list)
    assert [row["url"] for row in chosen] == [new["url"]]


def test_ms_in_a_korean_headline_routes_only_to_vendor_trends():
    row = {
        "title": "MS, 기업 고객 파트너 프로그램 개편",
        "description": "기업 고객을 대상으로 파트너 지원을 확대한다.",
        "url": "https://example.com/ms",
        "pub_date": "2026-12-11",
    }
    briefing = build_pr_brief([row], as_of=REVIEW_TIME)
    assert not briefing["industry"]
    assert briefing["vendor"][0]["vendor"] == "Microsoft"


@pytest.mark.parametrize("row", load_industry_sample(), ids=lambda row: row["id"])
def test_reader_examples_detect_market_signals_without_breaking_freshness(row):
    article = restore_candidate(row, {})
    same_day = article["_dt"] + timedelta(minutes=1)
    on_publication = build_pr_brief([article], as_of=same_day)
    assert not on_publication["vendor"]
    picked = on_publication["industry"][0]
    assert picked["kind"] == row["kind"]
    assert picked["evidence"].strip("…") in row["description"]
    if article["_dt"].date().isoformat() < "2026-12-10":
        assert build_pr_brief([article], as_of=REVIEW_TIME)["industry"] == []


def test_vendor_headline_promoting_single_product_remains_vendor_news():
    article = {
        "title": "어도비, 기업용 AI 시장 선점 위해 파이어플라이 연동 개편",
        "description": "외부 AI 도구와 연동하고 기업 고객을 지원한다.",
        "url": "https://example.com/firefly",
        "pub_date": "2026-12-11",
    }
    result = build_pr_brief([article], as_of=REVIEW_TIME)
    assert result["industry"] == []
    assert result["vendor"][0]["kind"] == "벤더 전략"


def test_market_comparison_with_evidence_outranks_opinion_and_copies_only_appear_once():
    market = next(row for row in load_industry_sample() if row["id"] == "work_agents_competition")
    editorial = next(row for row in load_sample() if row["id"] == "editorial")
    selected = build_pr_brief(
        [editorial, market, dict(market, url=market["url"] + "?ref=test")], as_of=REVIEW_TIME
    )
    assert [row["kind"] for row in selected["industry"]] == ["시장 경쟁", "기고·트렌드"]


def test_industry_search_terms_are_opt_in_and_do_not_repeat_existing_queries():
    start, now = briefing_window(REVIEW_TIME)
    existing_query = INDUSTRY_SEARCH_TERMS[0]
    cfg = {"groups": {"ai_ax": {"enabled": True, "queries": [{"text": existing_query, "enabled": True}]}}}
    with patch.object(monitoring, "fetch_articles_for_keyword", return_value={"articles": []}) as fetch:
        monitoring.fetch_daily_monitoring_candidates(start, now, media_config={}, _cfg=cfg)
        assert [call.kwargs["keyword"] for call in fetch.call_args_list] == [existing_query]
        fetch.reset_mock()
        monitoring.fetch_daily_monitoring_candidates(
            start, now, media_config={}, _cfg=cfg, include_industry_trends=True,
        )
        assert [call.kwargs["keyword"] for call in fetch.call_args_list] == list(INDUSTRY_SEARCH_TERMS)


def test_archive_keeps_the_third_day_without_changing_recent_recommendations():
    rows = load_sample() + load_industry_sample()
    candidates = [restore_candidate(row, {}) for row in rows]
    as_of = datetime(2026, 12, 11, 11, tzinfo=KST)
    brief = build_pr_brief(candidates, as_of=as_of)
    archive = build_monitoring_archive(candidates, as_of=as_of, latest_brief=brief, media_config={})
    assert list(archive) == ["2026-12-11", "2026-12-10", "2026-12-09"]
    assert all(article["pub_date"] == date for date, articles in archive.items() for article in articles)
    day_three = {article["title"]: article for article in archive["2026-12-09"]}
    assert any("게이트키퍼" in title for title in day_three)
    assert not any("게이트키퍼" in pick["title"] for picks in brief.values() for pick in picks)
    archive_urls = {article["url"] for items in archive.values() for article in items}
    assert {pick["url"] for picks in brief.values() for pick in picks} <= archive_urls
    security = [title for title, article in day_three.items() if is_security_article(article)]
    assert any("AI 안전법" in title for title in security)
    assert not any("투트랙" in title for title in security)


def test_archive_date_partition_preserves_same_title_on_two_different_days():
    start, end = briefing_window(REVIEW_TIME, days=3)
    articles = [
        {"title": "기업 보안 시장 동향 보고서", "url": f"https://example.com/{index}", "_dt": stamp}
        for index, stamp in enumerate([start - timedelta(seconds=1), start, start + timedelta(days=1)])
    ]
    response = {"articles": articles}
    cfg = {"groups": {"ai_ax": {"enabled": True, "queries": [{"text": "기업 보안", "enabled": True}]}}}
    with patch.object(monitoring, "fetch_articles_for_keyword", return_value=response):
        actual = monitoring.fetch_daily_monitoring_candidates(
            start, end, media_config={}, _cfg=cfg, exact_window=True, separate_title_dates=True,
        )
    assert [row["url"] for row in actual] == [articles[1]["url"], articles[2]["url"]]
