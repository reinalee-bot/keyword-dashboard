"""실제 기사 예시와 합성 경계 사례로 추천 동작을 확인한다."""
import pytest

from pr_brief import BRIEF_LIMIT, BRIEF_MINIMUM, build_pr_brief
from scripts.compare_pr_brief import load_sample


def test_samples_go_to_the_right_views_with_supporting_excerpt():
    for row in load_sample():
        result = build_pr_brief([row])
        is_vendor = row["group"] == "vendor"
        expected = {
            "industry": row["reference"] or (row["insights"] if not is_vendor else ""),
            "vendor": (row["reference"] or row["insights"]) if is_vendor else "",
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


def test_saved_sample_preserves_pr_examples_alongside_industry_news():
    briefing = build_pr_brief(load_sample())
    industry = briefing["industry"]
    assert len(industry) >= BRIEF_MINIMUM
    assert {"세미나·행사", "도입·실증", "협약·계약", "시장·운영 동향"} <= {
        row["kind"] for row in industry
    }
    assert all(row["vendor"] for row in briefing["vendor"])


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
        {"title": title, "description": description, "url": f"https://example.com/{index}"}
        for index, title in enumerate(headlines[view][:count])
    ]
    result = build_pr_brief(rows)[view]
    assert len(result) == min(count, BRIEF_LIMIT)
    assert len({row["url"] for row in result}) == len(result)


def test_vendor_name_in_search_query_is_not_a_vendor_mention():
    row = {
        "title": "구글 클라우드, 기업용 제미나이 에이전트 출시",
        "description": "외부 AI 플랫폼과 연동되고 기업 고객을 대상으로 제공되는 제품이다.",
        "url": "https://example.com/unrelated-vendor",
        "_matched_queries": ["vendor/Adobe"],
    }
    assert not build_pr_brief([row])["vendor"]


def test_microsoft_article_goes_to_the_business_area_evidenced_by_title_and_summary():
    framework = {
        "title": "Microsoft, 파트너 프로그램 개편",
        "url": "https://example.com/microsoft-partners",
    }
    public = dict(framework, description="공공기관을 대상으로 한 파트너 교육과 기술 지원을 개편한다.")
    cloud = dict(framework, description="Azure 파트너 교육과 클라우드 운영 지원 범위를 확대한다.")
    assert build_pr_brief([public])["vendor"][0]["company"] == "SPK"
    assert build_pr_brief([cloud])["vendor"][0]["company"] == "S.Pin"


def test_same_url_is_shown_once_per_view():
    row = next(row for row in load_sample() if row["id"] == "mcp")
    briefing = build_pr_brief([row, dict(row)])
    assert len(briefing["vendor"]) == 1
    assert briefing["vendor"][0]["stage"] == "시험·공개 단계"
