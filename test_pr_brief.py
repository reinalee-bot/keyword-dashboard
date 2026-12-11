"""실제 기사 예시와 합성 경계 사례로 추천 동작을 확인한다."""
from pr_brief import build_pr_brief
from scripts.compare_pr_brief import load_sample


def test_samples_go_to_the_right_views_with_supporting_excerpt():
    for row in load_sample():
        result = build_pr_brief([row])
        for view in ("reference", "insights"):
            if row[view]:
                top = result[view][0]
                assert top["kind"] == row[view], (row["id"], view, top["kind"])
                source = row["description"] if top["evidence_source"] == "요약" else row["title"]
                assert top["evidence"].strip("…") in source
                assert top["action"]
            else:
                assert not result[view], (row["id"], view)


def test_reference_covers_different_types_and_limits_results():
    rows = load_sample()
    briefing = build_pr_brief(rows)
    references = briefing["reference"]
    assert len(references) == 3
    assert {row["kind"] for row in references} == {"세미나·행사", "도입·실증", "협약·계약"}
    assert len(briefing["insights"]) == 5
    assert len({row["url"] for row in briefing["insights"]}) == 5


def test_vendor_name_in_search_query_is_not_a_vendor_mention():
    row = {
        "title": "구글 클라우드, 기업용 제미나이 에이전트 출시",
        "description": "외부 AI 플랫폼과 연동되고 기업 고객을 대상으로 제공되는 제품이다.",
        "url": "https://example.com/unrelated-vendor",
        "_matched_queries": ["vendor/Adobe"],
    }
    assert not build_pr_brief([row])["insights"]


def test_microsoft_article_goes_to_the_business_area_evidenced_by_title_and_summary():
    framework = {
        "title": "Microsoft, 파트너 프로그램 개편",
        "url": "https://example.com/microsoft-partners",
    }
    public = dict(framework, description="공공기관을 대상으로 한 파트너 교육과 기술 지원을 개편한다.")
    cloud = dict(framework, description="Azure 파트너 교육과 클라우드 운영 지원 범위를 확대한다.")
    assert build_pr_brief([public])["insights"][0]["company"] == "SPK"
    assert build_pr_brief([cloud])["insights"][0]["company"] == "S.Pin"


def test_same_url_is_shown_once_per_view():
    row = next(row for row in load_sample() if row["id"] == "mcp")
    briefing = build_pr_brief([row, dict(row)])
    assert len(briefing["insights"]) == 1
    assert briefing["insights"][0]["stage"] == "시험·공개 단계"
