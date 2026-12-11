"""공식 사업 소개에 공개된 SCK·STK 벤더와 검색어."""
import re

# 대표 검색어는 각각 한 번씩 검색한다. 제품 별칭은 기사 분류에 사용한다.
_PORTFOLIO = (
    ("Adobe", "SCK", "어도비", r"Adobe|(?:한국)?어도비|Firefly|파이어플라이|Photoshop|포토샵|Acrobat|Creative Cloud"),
    ("Microsoft", "SCK", "마이크로소프트",
     r"Microsoft|(?:한국)?마이크로소프트|MS(?=[\s,·’”'\"의가은는과]|$)|MS\s*(?:365|오피스)|Azure|애저|M365|Copilot|코파일럿|D365|Dynamics\s*365|다이나믹스\s*365"),
    ("Autodesk", "SCK", "오토데스크", r"Autodesk|오토데스크|AutoCAD|Revit|레빗|Fusion 360"),
    ("AhnLab", "SCK", "안랩", r"AhnLab|안랩"),
    ("지란지교소프트", "SCK", "지란지교소프트", r"지란지교소프트|오피스키퍼|오피스넥스트"),
    ("HackerOne", "SCK", "해커원", r"HackerOne|해커원"),
    ("Amplitude", "SCK", "앰플리튜드", r"Amplitude|앰플리튜드"),
    ("Proofpoint", "STK", "프루프포인트", r"Proofpoint|프루프포인트"),
    ("SailPoint", "STK", "세일포인트", r"SailPoint|세일포인트"),
    ("Ivanti", "STK", "이반티", r"Ivanti|이반티"),
    ("SealPath", "STK", "SealPath", r"SealPath|씰패스"),
    ("Dropbox", "STK", "드롭박스", r"Dropbox|드롭박스"),
    ("Splashtop", "STK", "스플래시탑", r"Splashtop|스플래시탑"),
    ("Flexera", "STK", "Flexera", r"Flexera|플렉세라"),
    ("Miro", "STK", "Miro 협업", r"Miro|미로(?=\s*(?:협업|보드))"),
    ("Pantone", "STK", "팬톤", r"Pantone|팬톤|판톤"),
    ("모두싸인", "STK", "모두싸인", r"모두싸인"),
    ("갖추", "STK", "GOTCHOO", r"GOTCHOO|갖추(?=[’”'\",]|$)"),
    ("Pearson", "STK", "피어슨", r"Pearson|피어슨"),
    ("LinkedIn", "STK", "링크드인", r"LinkedIn|링크드인"),
)
VENDOR_SEARCH_TERMS = tuple(search for _, _, search, _ in _PORTFOLIO)
_VENDOR_PATTERNS = tuple(
    (name, company, re.compile(rf"(?<![a-z0-9가-힣])(?:{aliases})(?![a-z0-9])", re.IGNORECASE))
    for name, company, _, aliases in _PORTFOLIO
)


def vendor_in_title(title):
    hits = [
        (match.start(), name, company)
        for name, company, pattern in _VENDOR_PATTERNS
        if (match := pattern.search(title))
    ]
    _, name, company = min(hits, default=(0, "", ""))
    return name, company
