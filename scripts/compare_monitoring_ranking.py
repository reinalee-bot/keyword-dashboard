"""같은 저장 샘플로 현재와 개편 전 PR 모니터링 순위를 비교한다."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import monitoring
import news_fetcher
from relevance_scorer import score_relevance

BASELINE = "8dfa4fac283979988083e119fcadfa166db971bc"
# 저장 샘플에는 과거 검색어만 보존돼 있다. 당시 검색어를 현재 모니터링 그룹으로 대응한다.
QUERY_GROUPS = {
    "AI 에이전트 기업": "ai_ax",
    "AX 디지털전환 기업": "ai_ax",
    "생성형 AI 도입 기업": "ai_ax",
    "랜섬웨어 침해 사고": "cloud_security",
    "클라우드 보안 취약점": "cloud_security",
    "제로트러스트 보안 기업": "cloud_security",
    "Microsoft 라이선스 IT솔루션": "vendor",
}


def load_baseline(path):
    if path:
        source = path.read_text(encoding="utf-8")
    else:
        source = subprocess.check_output(
            ["git", "show", f"{BASELINE}:monitoring.py"], cwd=ROOT, encoding="utf-8"
        )
    baseline = ModuleType("monitoring_baseline")
    baseline.__file__ = str(ROOT / "monitoring.py")
    exec(compile(source, baseline.__file__, "exec"), baseline.__dict__)
    return baseline


def restore_candidate(saved, media_config):
    title = saved["title"]
    description = saved.get("description", "")
    url = saved["url"]
    keyword = saved["keyword"]
    group = QUERY_GROUPS[keyword]
    media = news_fetcher.get_media_info(url, media_config)
    classified = news_fetcher.classify_article_extended(title, description, saved["media"], url)
    return {
        "title": title,
        "description": description,
        "url": url,
        "media_name": saved["media"],
        "pub_date": saved["pub_date"],
        "_dt": datetime.fromisoformat(saved["pub_date"]).replace(tzinfo=timezone.utc),
        "_media_tier": media.get("priority_tier", 99),
        "search_keyword": keyword,
        "_kw_title_score": int(keyword.lower() in title.lower()),
        "_multi_kw_count": 1,
        "_source_query": keyword,
        "_monitoring_group": group,
        "_matched_queries": [f"{group}/{keyword}"],
        "_matched_groups": [group],
        **classified,
        **score_relevance(title, description, query_keyword=keyword),
    }


def compare(baseline):
    media_config = news_fetcher.load_media_config()
    saved = json.loads((ROOT / "regression_collected.json").read_text(encoding="utf-8"))
    articles = [restore_candidate(row, media_config) for row in saved]
    articles = [
        row for row in articles
        if row["article_type"] != "제외 대상" and not row["_foreign_language"]
    ]
    before = baseline.select_daily_monitoring_articles(deepcopy(articles), media_config=media_config)
    after = monitoring.select_daily_monitoring_articles(deepcopy(articles), media_config=media_config)
    return len(saved), len(articles), before, after


def display_top_ten(label, ranked, other):
    other_ranks = {article["url"]: rank for rank, article in enumerate(other, 1)}
    print(f"\n{label}")
    for rank, article in enumerate(ranked[:10], 1):
        opposite_rank = other_ranks.get(article["url"], "미선정")
        print(f"{rank:2} | {opposite_rank} | {article['title']} | {article['url']}")
        print(f"     {article['_monitoring_priority']}점 | {article['_monitoring_category']} | "
              f"{article['_relevance_level']} | 긴급 리스크 {article['_is_risk_priority']}")
        if article.get("_sck_reason"):
            print(f"     {article['_sck_context']} | {', '.join(article['_sck_signals'])} | "
                  f"{article['_sck_reason']} | {article['_sck_evidence_source']} ‘{article['_sck_evidence']}’")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-file", type=Path, help="main 기준 monitoring.py 파일을 직접 지정")
    args = parser.parse_args()
    sample_size, candidate_count, before, after = compare(load_baseline(args.baseline_file))
    print(f"저장 {sample_size}건, 기사 유형·언어 필터 통과 {candidate_count}건, "
          f"개편 전 선정 {len(before)}건 → 개편 후 선정 {len(after)}건")
    display_top_ten("개편 전 상위 10건 | 개편 후 순위", before, after)
    display_top_ten("개편 후 상위 10건 | 개편 전 순위", after, before)


if __name__ == "__main__":
    main()
