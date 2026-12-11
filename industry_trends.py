"""업계에 파급되는 변화와 기사에서 확인할 근거."""
import re


INDUSTRY_SEARCH_TERMS = (
    "기업용 AI 에이전트",
    "업무 AI 비서",
    "AI 서비스 이용 순위",
    "기업용 AI 국내 출시",
    "클라우드 경쟁 규제",
    "AI 안전법",
)

_TECH = (
    r"AI(?![a-z0-9])|인공지능|클라우드|SaaS|기업용\s*(?:소프트웨어|SW)|정보보호|"
    r"사이버\s*보안|디지털\s*설계|산업\s*소프트웨어|ERP"
)
_AI_APP = r"제미나이|Gemini|챗GPT|ChatGPT|클로드|Claude|코파일럿|Copilot|생성형\s*AI"
_COMPETITION = (
    r"\d+\s*파전|양강\s*(?:구도|경쟁)|경쟁\s*(?:격화|본격화)|"
    r"(?:업계|시장)\s*(?:경쟁\s*)?구도"
)
_WORK_DETAIL = (
    r"(?:보고서|문서|회의\s*자료|영업\s*분석).{0,18}(?:초안|작성|제작|단축)|"
    r"(?:일정|회의).{0,10}(?:조율|조정)|(?:고객\s*요청|반복\s*업무).{0,18}(?:정리|처리|전담)|"
    r"(?:업무\s*도구|경쟁\s*서비스|외부\s*(?:앱|도구)).{0,18}(?:연동|호환|지원)|"
    r"(?:결제|데이터\s*삭제).{0,18}(?:승인|권한)|업무.{0,10}위임"
)
_POLICY_NEWS = r"규제\s*(?:강화|적용|도입)|게이트키퍼.{0,8}지정|법안.{0,10}(?:통과|발의)|안전법|입법"
_POLICY_IMPACT = (
    r"시장\s*지배력|게이트키퍼|경쟁\s*규제|디지털시장법|상호운용성|고객\s*신원\s*확인|"
    r"의무\s*(?:안전\s*)?평가|안전\s*평가|전환\s*비용|데이터\s*이전"
)
_DEMAND_DATA = (
    r"(?:연말|다운로드|이용률|시장\s*점유율).{0,15}(?:차트|순위|조사|집계)|"
    r"다운로드.{0,15}(?:1위|상위\s*\d+위)|(?:활성\s*이용자|기업\s*도입률).{0,20}\d"
)
_LOCAL_MARKET = r"국내|한국|기업용|엔터프라이즈|공공조달"
_BUSINESS_SHIFT = r"투트랙|사업\s*(?:세분화|분리|재편)|현지화|기업용.{0,12}(?:사업\s*확대|유통\s*확대)"
_SHIFT_DETAIL = (
    r"(?:소비자|개인)\s*사업.{0,24}(?:기업용|엔터프라이즈)\s*사업|"
    r"(?:별도|전담)\s*(?:책임자|대표|조직)|파트너.{0,18}(?:유통|공급|판매)\s*(?:확대|개편)"
)


def industry_angle(title, description, vendor):
    """도입 현장, 시장 경쟁, 수요 지표, 제도 변화의 근거가 있는 기사만 분류한다."""
    text = f"{title} {description}"
    if not re.search(_TECH + "|" + _AI_APP, text, re.IGNORECASE):
        return None
    # 벤더 이름이 제목에 있어도, 규제나 경쟁 구도 자체가 주제일 수 있다.
    if re.search(_POLICY_NEWS, title) and re.search(_POLICY_IMPACT, text):
        proposal = re.search(r"촉구|제안|요구|검토", title)
        stage = "제안·논의" if proposal else ""
        if not stage and "발의" in title:
            stage = "발의"
        if not stage and "게이트키퍼" in title and "지정" in title:
            stage = "지정"
        return (
            "정책·규제", 100, _POLICY_IMPACT,
            "클라우드와 기업 AI의 운영 기준에 영향을 줄 제도와 논의입니다.",
            "제안, 발의, 확정의 단계를 확인하고 적용 대상과 고객 운영에 미칠 영향을 살펴보세요.", stage,
        )
    if re.search(_COMPETITION, title) and re.search(_WORK_DETAIL, text):
        return (
            "시장 경쟁", 106, _WORK_DETAIL,
            "기업용 AI 선택에서 업무를 어디까지 위임할 수 있는지가 경쟁 기준으로 떠오릅니다.",
            "서비스마다 맡길 수 있는 업무와 연결 가능한 도구, 권한 관리 방식을 비교해 보세요.", "",
        )
    if vendor and not (
        re.search(r"까지|(?:등|와|과)\s*(?:연동|호환)", title)
        and re.search(r"경쟁\s*서비스|외부\s*업무\s*도구|경쟁사.{0,12}(?:도구|서비스)", description)
    ):
        return None
    if re.search(r"출시|공개|확대|선보|정식\s*제공", text) and re.search(_WORK_DETAIL, text):
        if re.search(r"(?:정식\s*(?:출시|서비스)|일반\s*제공)", text):
            stage = "정식 출시"
        else:
            stage = "시험·공개 단계" if re.search(r"프리뷰|미리보기|시험\s*제공|시범", text) else ""
        return (
            "업무 방식 변화", 99, _WORK_DETAIL,
            "기업이 AI에 실제로 맡길 수 있는 업무와 도입 범위를 보여줍니다.",
            "고객이 쓰는 업무 도구와 연결할 수 있는지, 어떤 작업에 사람의 승인이 필요한지 확인하세요.", stage,
        )
    if (re.search(_AI_APP, title, re.IGNORECASE) and re.search(_LOCAL_MARKET, text)
            and re.search(r"다운로드|이용률|점유율|도입률|이용자\s*수", text)):
        return (
            "이용·수요 지표", 93, _DEMAND_DATA,
            "국내 이용자가 접하는 AI 서비스의 변화를 보여주는 지표입니다.",
            "출처, 집계 기간, 플랫폼을 확인하고 고객의 실제 도입·사용 지표와 구분해 해석하세요.", "",
        )
    if re.search(_LOCAL_MARKET, text) and re.search(_BUSINESS_SHIFT, text):
        return (
            "시장 진출 전략", 98, _SHIFT_DETAIL,
            "국내 기업 고객을 어떻게 확보하고 지원할지 보여주는 시장 변화입니다.",
            "국내 파트너의 역할과 고객 도입 지원 체계가 어떻게 바뀌는지 확인하세요.", "",
        )
    return None
