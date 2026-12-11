"""커뮤니케이션팀과 임직원용 추천을 동일한 수집 기사에서 만든다."""
from datetime import datetime, time, timedelta, timezone
from itertools import groupby
import re

from article_context import DIRECT, INDUSTRY, assess_article_context
from industry_trends import industry_angle
from monitoring import _same_monitoring_event
from news_fetcher import _title_similarity, strip_html
from vendor_watchlist import vendor_in_title


BRIEF_MINIMUM = 6
BRIEF_LIMIT = 8


def _match(pattern, text):
    return re.search(pattern, text, re.IGNORECASE)


KST = timezone(timedelta(hours=9))
_PUBLIC = r"공공(?:시장|기관|\s+SW|\s+소프트웨어|\s*조달)|조달청|나라장터|다수공급자계약|교육청"
_CLOUD = r"Azure|애저|클라우드|데이터\s*센터|AI\s*인프라|MSP|AI\s*에이전트|FDE"
_SECURITY = r"보안|권한|인증|개인정보|\bMDR\b"
_BUSINESS = (
    _PUBLIC + "|" + _CLOUD + "|" + _SECURITY
    + r"|소프트웨어|라이선스|\bSaaS\b|생성형\s*AI|제조\s*AX|업무\s*자동화|고객\s*(?:센터|지원)|콘텐츠\s*제작|파트너\s*(?:사업|전략)"
)


def _business_owner(text, vendor, owner):
    if _match(_PUBLIC, text):
        return "SPK", "공공 IT 사업과 조달"
    if vendor == "Microsoft" and _match(r"Azure|애저|클라우드\s*운영|클라우드\s*전환|MSP", text):
        return "S.Pin", "Azure 운영과 기술 지원"
    if owner == "STK":
        return "STK", f"{vendor} 등 기업 솔루션"
    if owner:
        return owner, f"{vendor} 사업과 고객 지원"
    if _match(_SECURITY, text):
        return "SCK", "기업 보안과 고객 대응"
    if _match(_CLOUD, text):
        return "S.Pin", "클라우드 운영과 기업 AI 도입"
    return "SCK", "기업용 소프트웨어와 파트너 사업"


# 기사 주제와 함께 아래의 구체적인 내용이 있어야 각 추천 목록에 들어간다.
# 점수는 기사 유형별 기준과 근거를 정렬하는 내부 값이다.
_RULES = (
    ("reference", "세미나·행사", 85, False,
     r"파트너\s*(?:데이|행사)|세미나|워크숍|컨퍼런스|콘퍼런스|서밋",
     r"사업\s*(?:확대\s*)?전략|협력\s*방향|성공\s*사례|세션별|담당자.{0,20}발표|발표.{0,20}(?:전략|사례)|조찬.{0,20}세미나.{0,30}(?:대상|초청)",
     "행사 사진에 더해 발표 주제와 파트너·고객 사례를 확보하세요."),
    ("reference", "협약·계약", 85, False,
     r"파트너십.{0,10}체결|협약.{0,8}체결|총판\s*계약|공급\s*계약|업무협약",
     r"도입.{0,18}지원|기술\s*지원|공동\s*(?:마케팅|구축|사업)|구축.{0,12}지원|국내\s*공급|업무\s*(?:처리|자동화)|리빌딩",
     "양사의 역할과 고객 업무에서 달라지는 점을 자료로 확보하세요."),
    ("reference", "도입·실증", 85, False,
     r"도입\s*사례|사례연구|실증|현장.{0,24}적용|전사.{0,8}(?:도입|적용)|구축\s*완료",
     r"공정\s*(?:최적화|지식\s*검색)|품질\s*(?:이상\s*)?분석|예지\s*정비|고객\s*(?:업무|데이터)|업무\s*자동화|보안\s*체계\s*고도화|문서\s*검색|실제\s*업무",
     "고객의 과제와 적용 범위를 확인하고 실증·운영·성과를 각각 기록하세요."),
    ("reference", "현장 취재", 77, False,
     r"현장|MWC\s*(?:라이브|26)|전시|체험기|기자가 직접",
     r"(?:기자가|관람객이)\s*(?:직접|체험)|손그림|편집\s*화면|시연.{0,15}(?:순서|장면|영상)|현장\s*데모",
     "기자가 따라 해볼 수 있는 시연 순서와 결과 화면을 준비하세요."),
    ("reference", "기고·트렌드", 74, False,
     r"기고|기획|해설|트렌드|시장동향|전환|업무를 다시 설계",
     r"도제\s*부채|인재\s*육성|운영\s*원칙|운영\s*과제|(?:여러|복수)\s*기업|(?:성과|비용)\s*비교|복수 사례|IT\s*예산|권한\s*통제",
     "기사의 문제 제기에 대응할 우리 현장 사례나 전문가 의견을 찾아보세요."),
    ("insights", "벤더 실적", 86, True,
     r"분기\s*(?:실적|매출)|연간\s*(?:실적|매출)|실적\s*발표|회계연도|가이던스",
     r"매출\s*전망|구독\s*매출|사업부\s*매출|AI.{0,18}매출|수주\s*지표|잔여이행의무|파트너\s*매출",
     "실적과 전망을 구분하고 사업별 매출이나 고객 수요 변화에 주목하세요."),
    ("insights", "비판·쟁점", 89, False,
     r"인상|논란|비판|소송|중단|차질|규제|결함|한계|우려|조사|인수.{0,16}재검토|reassess.{0,30}acquisition",
     r"(?:구독|라이선스|크레딧).{0,18}(?:인상|해지|환불|불만|소송|제한)|"
     r"서비스\s*(?:장애|중단)|(?:규제당국|규제기관).{0,16}(?:조사|제재)|"
     r"(?:저작권|개인정보).{0,15}(?:분쟁|소송|유출)|고객.{0,18}(?:해지|전환|비용\s*부담)|"
     r"인수.{0,15}(?:가격|절차|조건).{0,20}(?:문제|우려|재검토)",
     "보도에서 확인된 사실과 평가를 분리하고 고객 문의 가능성을 살펴보세요."),
    ("insights", "벤더 전략", 84, True,
     r"전략|연동|통합|지원\s*종료|개편|라이선스\s*변경|파트너\s*프로그램|"
     r"ERP\s*실행|특허.{0,10}출원|올해의\s*(?:컬러|색)",
     r"외부\s*AI|로컬\s*MCP|원본\s*(?:작업\s*)?파일|파트너\s*(?:교육|지원|프로그램)|"
     r"(?:라이선스|구독료|과금).{0,15}(?:변경|개편|정책)|기술\s*지원\s*종료|기업\s*고객|"
     r"ERP\s*실행|디지털자산.{0,25}(?:양자내성암호|PQC)|디자인.{0,14}(?:브랜드\s*협업|적용|트렌드)",
     "기능 공개 단계와 고객·파트너가 실제 적용할 수 있는 범위를 확인하세요."),
    ("insights", "시장·운영 동향", 82, False,
     r"전망|보고서|기고|실증|전환|공사\s*중단|역량\s*확보|업무를 다시 설계|파트너\s*(?:데이|십)",
     r"(?:AI\s*에이전트|에이전트).{0,22}(?:신원|권한)|도제\s*부채|인재\s*육성|공정\s*최적화|"
     r"데이터\s*센터.{0,20}(?:공사\s*중단|공급\s*차질)|자금\s*조달|전력\s*확보|현장\s*구현|"
     r"공공.{0,8}(?:사업|시장|SW).{0,18}전략|여러\s*기업|(?:운영|접근)\s*(?:체계|권한)|보안\s*검증",
     "같은 변화가 관련 고객이나 파트너의 현장에서도 나타나는지 확인하세요."),
)
_FORECAST = r"전망\s*보고서|전망하다|전망했다|전망이다"
_BETA = r"베타|시험판|미리\s*공개"
_SYNTHETIC_STAGE = r"예정|계획|추진"


def _evidence(title, description, pattern):
    for text, label in ((description, "요약"), (title, "제목")):
        clauses = re.split(r"(?<=[.!?。])\s+", text)
        for clause in clauses:
            if match := _match(pattern, clause):
                start = max(0, match.start() - 55)
                end = min(len(clause), match.end() + 65)
                snippet = ("…" if start else "") + clause[start:end].strip()
                return snippet + ("…" if end < len(clause) else ""), label
    return "", ""


def _qualify(article):
    title = strip_html(article.get("title") or "")
    description = strip_html(article.get("description") or "")
    if not (title and article.get("url")):
        return []
    text = f"{title} {description}"
    vendor, owner = vendor_in_title(title)
    base = {
        "title": title, "url": article["url"], "media_name": article.get("media_name", ""),
        "pub_date": article.get("pub_date", ""), "_dt": article.get("_dt"),
    }
    angle = industry_angle(title, description, vendor)
    if angle:
        kind, priority, detail, reason, action, stage = angle
        evidence, source = _evidence(title, description, detail)
        if evidence:
            company, _ = _business_owner(text, "", "")
            return [{
                **base, "section": "insights", "kind": kind, "company": company, "vendor": "",
                "reason": reason, "evidence": evidence, "evidence_source": source,
                "action": action, "stage": stage, "_score": priority + (3 if source == "요약" else 0),
            }]
    context = assess_article_context(article)
    business = _match(_BUSINESS, text) or context.label in {INDUSTRY, DIRECT}
    if not (business or vendor):
        return []
    company, business_area = _business_owner(text, vendor, owner)
    # 직접 언급은 기존 종합 모니터링에서 별도로 우선 처리된다.
    picks = []
    for section, kind, priority, vendor_required, trigger, detail, action in _RULES:
        if (vendor_required and not vendor) or not _match(trigger, text):
            continue
        evidence, source = _evidence(title, description, detail)
        if not evidence:
            continue
        if kind == "벤더 실적":
            reason = f"{vendor}의 실적과 다음 회계연도 전망에서 성장 사업이나 수요 신호를 확인할 수 있습니다."
        elif kind == "비판·쟁점":
            reason = f"{business_area}에서 고객이나 파트너가 확인할 쟁점이 있습니다."
        elif kind == "벤더 전략":
            reason = f"{vendor}의 제품·사업 변화가 {business_area}에 어떤 영향을 줄지 살펴볼 수 있습니다."
        elif section == "reference":
            reason = f"{business_area}에서 {kind} 기사를 준비할 때 어떤 근거를 담는지 참고할 수 있습니다."
        else:
            reason = f"{business_area}의 변화가 현장에 어떤 영향을 줄지 살펴볼 수 있습니다."
        stage = ""
        if _match(_BETA, text):
            stage = "시험·공개 단계"
        elif kind == "도입·실증" and _match(r"실증", text):
            stage = "실증"
        elif _match(r"특허.{0,10}출원", text):
            stage = "특허 출원"
        elif _match(_FORECAST, text):
            stage = "전망"
        elif kind == "세미나·행사" and _match(_SYNTHETIC_STAGE, title) and not _match(r"성료|열었다|개최했다", text):
            stage = "예정"
        picks.append({
            **base, "section": section, "kind": kind,
            "vendor": vendor, "company": company, "reason": reason, "evidence": evidence,
            "evidence_source": source, "action": action, "stage": stage,
            "_score": priority + (3 if source == "요약" else 0) + (2 if _match(trigger, title) else 0),
        })
    return picks


def _event_subject(title):
    plain = re.sub(r"^(?:\s*\[[^\]]+\]\s*)+", "", title)
    subject, separator, _ = plain.partition(",")
    return " ".join(subject.casefold().split()) if separator else ""


def _same_story(pick, previous):
    if pick["url"] == previous["url"] or _title_similarity(pick["title"], previous["title"]) >= 0.9:
        return True
    subject = _event_subject(pick["title"])
    return (
        pick["kind"] == previous["kind"] and bool(subject)
        and subject == _event_subject(previous["title"])
        and _same_monitoring_event(pick, previous)
    )


def _representatives(picks, *, prefer_examples=False, diversify_vendors=False):
    def rank_key(pick):
        bonus = 10 if prefer_examples and pick["section"] == "reference" else 0
        return (pick["pub_date"], pick["_score"] + bonus)

    ranked = sorted(picks, key=rank_key, reverse=True)
    if diversify_vendors:
        ranked = [
            pick
            for _, day in groupby(ranked, key=lambda row: row["pub_date"])
            for pick in _one_each_then_rest(day)
        ]
    selected = []
    for pick in ranked:
        if any(_same_story(pick, previous) for previous in selected):
            continue
        selected.append(pick)
        if len(selected) == BRIEF_LIMIT:
            break
    return selected


def _one_each_then_rest(day):
    seen = set()
    repeats = []
    for pick in day:
        if pick["vendor"] in seen:
            repeats.append(pick)
        else:
            seen.add(pick["vendor"])
            yield pick
    yield from repeats


def briefing_window(as_of, *, days=2):
    """오늘을 포함한 한국시간 날짜 수만큼 조회 범위를 계산한다."""
    local = as_of.astimezone(KST)
    start = local.date() - timedelta(days=days - 1)
    return datetime.combine(start, time.min, KST), local


def recent_brief_articles(articles, *, as_of, days=2):
    start, end = briefing_window(as_of, days=days)
    recent = []
    for article in articles:
        published = article.get("_dt")
        if isinstance(published, datetime) and published.tzinfo is not None:
            local = published.astimezone(KST)
            if start <= local <= end:
                recent.append({
                    **article, "pub_date": local.date().isoformat(),
                    "pub_datetime": local.strftime("%Y-%m-%d %H:%M"),
                })
            continue
        # 날짜만 저장된 검증 자료를 허용한다. 발행일이 없거나 형식이 틀린 자료는 표시하지 않는다.
        try:
            date_value = datetime.strptime(article.get("pub_date") or "", "%Y-%m-%d").date()
        except (TypeError, ValueError):
            continue
        if start.date() <= date_value <= end.date():
            recent.append(article)
    return recent


def build_pr_brief(articles, *, as_of=None):
    """최신 기사에서 업계 파급 효과와 벤더 자체 소식을 분류한다."""
    as_of = as_of if as_of is not None else datetime.now(KST)
    industry, vendors = [], []
    for article in recent_brief_articles(articles, as_of=as_of):
        for pick in _qualify(article):
            if pick["vendor"]:
                vendors.append(pick)
            else:
                industry.append(pick)
    return {
        "industry": _representatives(industry, prefer_examples=True),
        "vendor": _representatives(vendors, diversify_vendors=True),
    }
