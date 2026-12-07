"""기사 추천 맥락과 근거 표시의 회귀 테스트."""
from datetime import datetime, timezone

from article_context import DIRECT, INDUSTRY, REFERENCE, assess_article_context
from monitoring import select_daily_monitoring_articles


def candidate(title, description="", *, key, level="낮음", score=0, group="ai_ax", tier=2):
    return {
        "title": title,
        "description": description,
        "url": f"https://example.com/{key}",
        "media_name": f"매체 {key}",
        "_dt": datetime(2026, 7, 22, tzinfo=timezone.utc),
        "pub_date": "2026-07-22",
        "_media_tier": tier,
        "_matched_groups": [group],
        "_matched_queries": [f"{group}/Microsoft"],
        "_relevance_level": level,
        "_relevance_score": score,
        "article_type": "일반 기사",
    }


def test_selector_prefers_direct_coverage_and_customer_adoption_to_vendor_overlap():
    vendor = candidate("Microsoft가 신제품을 공개", key="vendor", level="높음", score=90, group="vendor")
    customer = candidate(
        "A은행, 전산 업무 개편",
        "A은행이 내부 문서 검색에 Azure AI 에이전트를 전사 도입했다.",
        key="customer",
    )
    owned = candidate("S.Pin Technology, 신규 대표 선임", key="owned")
    ranked = select_daily_monitoring_articles([vendor, customer, owned], media_config={})
    assert [(row["url"].rsplit("/", 1)[-1], row["_sck_context"]) for row in ranked] == [
        ("owned", DIRECT), ("customer", INDUSTRY), ("vendor", REFERENCE)
    ]
    assert ranked[1]["_sck_evidence_source"] == "요약"
    assert "Azure AI 에이전트를 전사 도입했다" in ranked[1]["_sck_evidence"]
    assert "고객 도입·공급 사례" in ranked[1]["_sck_reason"]


def test_partner_and_operational_changes_have_distinct_evidence():
    partner = assess_article_context({"title": "A사, Azure 운영을 위한 기술 지원 파트너 선정"})
    operations = assess_article_context({"title": "NGINX 인그레스 종료에 클라우드 이전 지원"})
    assert partner.label == operations.label == INDUSTRY
    assert partner.signals == ("파트너 역할",)
    assert operations.signals == ("운영 변화",)
    assert "인그레스 종료" in operations.evidence


def test_company_and_context_do_not_come_from_query_or_unrelated_sentences():
    namesake = assess_article_context({
        "title": "스타벅스 SCK컴퍼니 프로모션. 고객 서베이에 Microsoft Forms 사용.",
        "_matched_queries": ["company/SCK"],
    })
    scattered = assess_article_context({
        "title": "Adobe 디자인 도구 공개",
        "description": "날씨가 바뀌었다. 인근 도로에 새 결제 방식을 적용했다.",
    })
    assert namesake.label == scattered.label == REFERENCE


def test_separate_sentences_do_not_turn_proposals_into_adoption():
    speculative = assess_article_context({
        "title": "Azure 클라우드의 전사 적용 검토",
        "description": "도입하지 않기로 했다. 전환 계획도 보류됐다.",
    })
    assert speculative.label == REFERENCE


def test_cluster_representative_retains_the_article_with_supporting_evidence():
    title = "A사, 클라우드 사업 관련 새 소식"
    generic = candidate(title, key="generic", tier=1, level="높음", score=80)
    detailed = candidate(title, "A사가 ERP에 Azure를 전사 적용했다.", key="detailed", tier=3)
    ranked = select_daily_monitoring_articles([generic, detailed], media_config={})
    assert [row["url"] for row in ranked] == [detailed["url"]]
    assert ranked[0]["_sck_evidence_source"] == "요약"


def test_owned_incident_keeps_urgent_priority():
    regular = candidate("SCK Corp. 총판 계약 체결", key="regular", level="높음", score=90)
    incident = candidate("에쓰씨케이 개인정보 유출 확인", key="urgent")
    incident["_relevance_type"] = "리스크"
    ranked = select_daily_monitoring_articles([regular, incident], media_config={})
    assert ranked[0]["url"] == incident["url"]
    assert ranked[0]["_is_risk_priority"] is True
