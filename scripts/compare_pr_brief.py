"""기존 모니터링과 새 추천 화면을 같은 고정 기사 목록으로 비교한다.

자료는 실제 기사 제목과 검토자가 작성한 짧은 요약으로 구성했다.
example.com 주소 두 건은 주가 단신과 비판 기사 조건을 확인하는 합성 사례다.
"""
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import monitoring
import news_fetcher
from pr_brief import KST, build_pr_brief
from relevance_scorer import score_relevance


def load_sample():
    return json.loads(Path(__file__).with_name("pr_brief_sample.json").read_text(encoding="utf-8"))


def load_industry_sample():
    return json.loads(Path(__file__).with_name("pr_industry_reference_sample.json").read_text(encoding="utf-8"))


def restore_candidate(row, media_config):
    title, description = row["title"], row["description"]
    keyword, group, url = row["keyword"], row["group"], row["url"]
    media = news_fetcher.get_media_info(url, media_config)
    return {
        **row,
        "_dt": datetime.fromisoformat(row.get("published_at") or row["pub_date"]).replace(tzinfo=KST),
        "_media_tier": media.get("priority_tier", 99),
        "search_keyword": keyword,
        "_kw_title_score": int(keyword.lower() in title.lower()),
        "_multi_kw_count": 1,
        "_matched_queries": [f"{group}/{keyword}"],
        "_matched_groups": [group],
        **news_fetcher.classify_article_extended(title, description, row["media_name"], url),
        **score_relevance(title, description, query_keyword=keyword),
    }


def main():
    media_config = news_fetcher.load_media_config()
    sample = [restore_candidate(row, media_config) for row in load_sample() + load_industry_sample()]
    sample = [
        row for row in sample
        if row["article_type"] != "제외 대상" and not row["_foreign_language"]
    ]
    existing = monitoring.select_daily_monitoring_articles(deepcopy(sample), media_config=media_config)
    as_of = datetime(2026, 12, 11, 23, 59, tzinfo=KST)
    views = build_pr_brief(sample, as_of=as_of)
    print(f"공통 입력 {len(sample)}건 · 최신 화면의 기준일 {as_of.date()} KST")
    print("\n기존 모니터링")
    for rank, article in enumerate(existing, 1):
        print(f"{rank} | {article['id']} | {article['_monitoring_category']} | {article['title']}")
    for section, title in (("industry", "업계 동향"), ("vendor", "벤더 동향")):
        print(f"\n{title}")
        for rank, article in enumerate(views[section], 1):
            print(f"{rank} | {article['pub_date']} | {article['kind']} | {article['company']} | {article['title']}")
            print(f"  {article['evidence_source']} | {article['evidence']}")
            print(f"  {article['action']}")


if __name__ == "__main__":
    main()
