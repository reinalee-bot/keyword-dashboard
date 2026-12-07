"""저장된 기사 제목·요약에서 SCK 모니터링 맥락과 인용 근거를 찾는다."""
import re
from dataclasses import dataclass

from news_fetcher import strip_html


DIRECT = "자사·관계사 직접 언급"
INDUSTRY = "사업 관련 업계 변화"
REFERENCE = "일반 참고"
_CONTEXT_ORDER = {DIRECT: 0, INDUSTRY: 1, REFERENCE: 2}

_OFFICIAL_NAME = re.compile(
    r"에쓰씨케이|에쓰핀\s*테크놀로지|"
    r"(?<![a-z0-9])(?:SCK\s+Corp\.?|S\.?\s*Pin\s+Technology)(?![a-z0-9])",
    re.IGNORECASE,
)
_COMPANY_ABBR = re.compile(r"(?<![a-z0-9])(?:SCK|STK|SPK)(?![a-z0-9])", re.IGNORECASE)
_OTHER_SCK = re.compile(r"SCK\s*컴퍼니|스타벅스|신세계|이마트", re.IGNORECASE)
_COMPANY_CONTEXT = re.compile(
    r"Microsoft|마이크로소프트|Adobe|어도비|Autodesk|오토데스크|"
    r"총판|리셀러|공식 파트너|소프트웨어 라이선스|SW 라이선스|IT 솔루션|클라우드",
    re.IGNORECASE,
)

# 검색어가 아닌 기사 문구를 사업 영역과 연결한다.
_TOPICS = tuple(
    (label, re.compile(pattern, re.IGNORECASE))
    for label, pattern in (
        ("공공 IT 조달", r"공공\s*조달|조달청|나라장터|조달\s*등록|(?<![a-z0-9])(?:SBOM|N2SF)(?![a-z0-9])"),
        ("기업용 SW 유통", r"라이선스|소프트웨어|디지털뱅킹|"
         r"(?<![a-z0-9])(?:SaaS|M365|Microsoft 365|Office 365|VPN)(?![a-z0-9])"),
        ("보안 솔루션", r"사이버\s*보안|정보\s*보호|데이터\s*보안|보안\s*(?:체계|솔루션|서비스|인증|위협|패치|정책)|"
         r"(?:영상|PC|엔드포인트)\s*보안|제로\s*트러스트|패스워드리스|랜섬웨어|"
         r"계정 탈취|개인정보 유출|침해 사고|(?<![a-z0-9])MDR(?![a-z0-9])"),
        ("클라우드 구축·운영", r"클라우드|데이터\s*센터|(?<![a-z0-9])(?:Azure|MSP|NGINX|Kubernetes)(?![a-z0-9])"),
        ("기업 AI·업무 자동화", r"AI\s*에이전트|에이전틱\s*AI|생성형\s*AI|업무\s*자동화|"
         r"문서\s*검색|AI\s*상담|AI\s*전환|자율\s*공장|AI\s*데이터센터|"
         r"(?<![a-z0-9])(?:AX|Copilot)(?![a-z0-9])"),
        ("콘텐츠 제작·설계 SW", r"Adobe|어도비|Autodesk|오토데스크|사진 편집|설계\s*도면|"
         r"(?<![a-z0-9])(?:Firefly|Photoshop|Acrobat|AutoCAD|Fusion 360|BIM)(?![a-z0-9])"),
    )
)
_ACTIONS = tuple(
    (kind, use, re.compile(pattern, re.IGNORECASE))
    for kind, use, pattern in (
        ("고객 도입", "고객 도입·공급 사례를 비교할 때", r"공급\s*계약|구축\s*완료|도입\s*완료|전사\s*(?:배포|적용|도입)|"
         r"(?:도입|구축|적용|채택|전환|공급)(?:했|했다|했다는|한다|한 뒤|하고 있|해\s|하며|됐다|되면서)|"
         r"(?:도입|구축|적용|채택|공급)(?=$|[’”'\"…,.])"),
        ("파트너 역할", "파트너 역할과 공급 방식을 비교할 때", r"총판\s*(?:계약|선정|맡|으로)|"
         r"공식\s*(?:총판|리셀러)|구축\s*파트너|기술\s*지원\s*파트너|"
         r"공급기업\s*선정|조달(?:청)?\s*등록|(?:공동\s*구축|공동\s*공급|공동\s*운영)"),
        ("기술 지원", "고객 기술 지원 범위를 비교할 때", r"(?:보안|기술)\s*지원.{0,22}(?:관리|제공|공급)"),
        ("운영 변화", "고객 운영과 지원에 미칠 영향을 살필 때", r"지원\s*종료|서비스\s*종료|"
         r"(?:NGINX\s*)?인그레스\s*종료|마이그레이션|(?:요금|구독료|라이선스\s*가격)\s*(?:인상|인하|변경)|"
         r"(?:라이선스|과금|구독)\s*(?:정책|체계|방식|조건)\s*(?:개편|변경|전환)|"
         r"보안\s*(?:체계|운영)\s*(?:고도화|개편|전환)|(?:패치|접근권한)\s*관리\s*제공|"
         r"(?:구독\s*매출|운영\s*비용).{0,10}(?:확대|감소|증가|절감)"),
        ("인프라 확충", "클라우드 인프라 투자 흐름을 살필 때",
         r"데이터\s*센터\s*용량.{0,8}(?:증설|확충)|데이터\s*센터.{0,12}대규모\s*증설"),
    )
)
# 계획·필요성만 거론하거나 도입을 부인하는 구절은 실행 근거에서 제외한다.
_UNCONFIRMED_AFTER = re.compile(
    r"^\s*(?:을\s*|를\s*|의\s*)?(?:검토|고려|여부|가능성|필요|계획|예정|전망|논의|목표|제안|"
    r"촉구|기대|할까|해야|한다면|하지\s*않|되지\s*않|보류|미정|지연)"
)
_UNCONFIRMED_BEFORE = re.compile(r"(?:\b미|(?:예상|가상의?|예정)\s*)$")
_UNIT_BREAK = re.compile(r"(?<!\bCorp\.)(?<=[.!?。])\s+|[\r\n;]+", re.IGNORECASE)
_MAX_GAP = 52
_MAX_EXCERPT = 140


@dataclass(frozen=True)
class ArticleContext:
    label: str
    reason: str
    evidence: str
    source: str
    signals: tuple[str, ...] = ()

    @property
    def order(self):
        concrete = sum(kind != "인프라 확충" for kind in self.signals)
        return (_CONTEXT_ORDER[self.label], -concrete, -len(self.signals))


def _company_match(text):
    match = _OFFICIAL_NAME.search(text)
    if match:
        return match
    if _OTHER_SCK.search(text) or not _COMPANY_CONTEXT.search(text):
        return None
    return _COMPANY_ABBR.search(text)


def _article_units(article):
    for field, source in (("title", "제목"), ("description", "요약")):
        clean = strip_html(article.get(field) or "")
        for unit in _UNIT_BREAK.split(clean):
            unit = " ".join(unit.split()).strip()
            if unit:
                yield source, unit


def _excerpt(unit, start=0, end=0):
    if len(unit) <= _MAX_EXCERPT:
        return unit
    left = max(0, (start + end - _MAX_EXCERPT) // 2)
    right = left + _MAX_EXCERPT
    return f"{'…' if left else ''}{unit[left:right].strip()}{'…' if right < len(unit) else ''}"


def _gap(first, second):
    return max(0, first.start() - second.end(), second.start() - first.end())


def _article_signals(unit):
    topics = [(label, match) for label, pattern in _TOPICS for match in pattern.finditer(unit)]
    if not topics:
        return
    for kind, use, pattern in _ACTIONS:
        for action in pattern.finditer(unit):
            if (_UNCONFIRMED_AFTER.search(unit[action.end():])
                    or _UNCONFIRMED_BEFORE.search(unit[max(0, action.start() - 10):action.start()])):
                continue
            label, topic = min(topics, key=lambda row: _gap(row[1], action))
            gap = _gap(topic, action)
            if gap <= _MAX_GAP:
                start = min(topic.start(), action.start())
                end = max(topic.end(), action.end())
                yield gap, kind, label, use, start, end


def assess_article_context(article):
    """순위와 화면 문구가 같은 기사 근거를 쓰도록 한 번에 판정한다."""
    units = list(_article_units(article))
    direct = next(
        ((source, unit, match) for source, unit in units if (match := _company_match(unit))),
        None,
    )
    signals = [
        (gap, kind, label, use, source, unit, start, end)
        for source, unit in units
        for gap, kind, label, use, start, end in _article_signals(unit)
    ]
    if direct:
        source, unit, match = direct
        # 직접 언급과 실행 근거가 같은 구절에 있을 때만 자사 활동의 근거로 표시한다.
        related = [signal for signal in signals if signal[4:6] == (source, unit)]
        kinds = tuple(dict.fromkeys(signal[1] for signal in related))
        if related:
            _, _, _, use, _, _, start, end = min(related, key=lambda signal: signal[0])
            start, end = min(start, match.start()), max(end, match.end())
            return ArticleContext(
                DIRECT, f"{match.group()}가 언급된 기사로, {use} 볼 만합니다.",
                _excerpt(unit, start, end), source, kinds,
            )
        return ArticleContext(
            DIRECT, f"{match.group()} 직접 언급을 확인하고 대외 보도 맥락을 파악할 수 있습니다.",
            _excerpt(unit, match.start(), match.end()), source,
        )
    if signals:
        _, _, label, use, source, unit, start, end = min(signals, key=lambda signal: signal[0])
        kinds = tuple(dict.fromkeys(signal[1] for signal in signals))
        return ArticleContext(
            INDUSTRY, f"SCK의 {label} 사업에서 {use} 참고할 만합니다.",
            _excerpt(unit, start, end), source, kinds,
        )
    for source, unit in units:
        for label, pattern in _TOPICS:
            if match := pattern.search(unit):
                return ArticleContext(
                    REFERENCE, f"{label} 관련 시장·기술 동향을 파악할 때 참고할 수 있습니다.",
                    _excerpt(unit, match.start(), match.end()), source,
                )
    source, unit = units[0] if units else ("", "")
    return ArticleContext(
        REFERENCE, "보도 흐름을 파악할 때 참고할 수 있습니다.", _excerpt(unit), source,
    )
