"""AS 처리 내역 엑셀을 그래프에 넣기 좋은 표로 정리한다

엑셀만 보고 고칠 수 있는 것만 고친다. 어느 상품, 어느 고객인지 찾는 건 그래프를 봐야 해서 링킹 단계에서 한다.
고칠 수 없는 칸은 행을 버리지 않고 비워 둔 채 problems 에 모아 보고한다.

uv run python -m excel_kg.clean
"""
import re
from datetime import date, datetime
from pathlib import Path

import pandas as pd

XLSX = Path(__file__).parent.parent / "data" / "excel" / "as_records.xlsx"

# value_counts 로 실제 적힌 말을 모아 만든 사전. 표준 이름은 보증 정책(실습 3)의 불만, 처리 이름을 따른다
ISSUES = {
    "방수 불량": ["이음새 누수", "바닥 침수", "방수 불량", "비 새는 증상"],
    "지퍼 고장": ["지퍼 파손", "지퍼 안 잠김", "지퍼 고장"],
    "코팅 벗겨짐": ["코팅 벗겨짐", "코팅 박리", "눌어붙음"],
    "파손": ["배송 파손", "파손 도착", "찌그러짐"],
    "구성품 누락": ["구성품 누락", "부품 빠짐", "부속 모자람"],
    "프레임 휨": ["프레임 휨", "다리 휘어짐"],
    "점등 불량": ["점등 불량", "불 안 켜짐"],
    "손잡이 흔들림": ["손잡이 흔들림", "손잡이 유격"],
    "표면 들뜸": ["표면 들뜸", "표면 일어남"],
}
DECISIONS = {
    "교환": ["교환", "교환 완료", "새 상품 발송"],
    "수리": ["수리", "무상수리", "수리 접수"],
    "환불": ["환불", "환불(카드취소)", "전액 환불"],
    "거절": ["거절", "거절 - 기간 경과", "보증 불가 안내"],
    "구성품 발송": ["구성품 발송", "부품 재발송"],
}
# 비고는 자유 글이라 낱말이 들어 있는지만 본다
NOTE_KINDS = {
    "응대 주의": ["응대 주의", "고성", "욕설", "블랙컨슈머", "상급자"],
    "매너 좋음": ["매너 좋음", "친절", "감사"],
}
CHANNELS = ["게시판", "전화"]
CUSTOMER = re.compile(r"(?P<name>[가-힣]{2,4})\s*(?:고객님)?\s*(?:\((?P<city>[가-힣]+)\))?")


def lookup(table):
    words = {w: standard for standard, ws in table.items() for w in ws}

    def parse(value):
        if str(value).strip() not in words:
            raise ValueError("사전에 없는 말")
        return words[str(value).strip()]
    return parse


def parse_date(value, year, not_before=None):
    """날짜 칸, '2026.9.14', '26.9.14', '2026/09/14', '9월 14일' 을 date 로"""
    if isinstance(value, datetime):
        return value.date()
    s = str(value).strip()
    if m := re.fullmatch(r"(\d{4})[./-](\d{1,2})[./-](\d{1,2})", s):
        y, mo, d = map(int, m.groups())
    elif m := re.fullmatch(r"(\d{2})\.(\d{1,2})\.(\d{1,2})", s):
        y, mo, d = 2000 + int(m[1]), int(m[2]), int(m[3])
    elif m := re.fullmatch(r"(\d{1,2})월\s*(\d{1,2})일", s):
        # 연도를 안 적었으면 시트 연도로 본다. 12월 말 접수, 1월 초 처리처럼 해를 넘기면 다음 해다
        y, mo, d = year, int(m[1]), int(m[2])
        if not_before and date(y, mo, d) < not_before:
            y += 1
    else:
        raise ValueError("날짜 형식을 모름")
    return date(y, mo, d)


def parse_number(value):
    """빈칸이 섞인 열은 pandas 가 61.0 처럼 소수로 읽어서, 정수로 되돌린다. '#860', '860번' 도 숫자만 남긴다"""
    if pd.isna(value):
        return None
    if isinstance(value, (int, float)) and float(value).is_integer():
        return int(value)
    if m := re.fullmatch(r"#?\s*(\d+)\s*번?", str(value).strip()):
        return int(m[1])
    raise ValueError("번호 형식을 모름")


def parse_customer(value):
    if not (m := CUSTOMER.fullmatch(str(value).strip())):
        raise ValueError("이름 형식을 모름")
    return m["name"], m["city"]


def parse_phone(value):
    """(전체 번호, 뒷자리 4개). '01012345678' 도 '010-1234-5678' 로 맞추고, '뒷자리 5678' 은 뒷자리만"""
    if pd.isna(value):
        return None, None
    digits = re.sub(r"\D", "", str(value))
    if len(digits) == 11 and digits.startswith("010"):
        return f"{digits[:3]}-{digits[3:7]}-{digits[7:]}", digits[-4:]
    if len(digits) == 4:
        return None, digits
    raise ValueError("연락처 형식을 모름")


def parse_channel(value):
    if value not in CHANNELS:
        raise ValueError("모르는 접수 경로")
    return value


def note_kind(value):
    if pd.isna(value):
        return None
    return next((kind for kind, words in NOTE_KINDS.items() if any(w in value for w in words)), None)


def clean(path=XLSX):
    """정리한 표와, 고치지 못한 칸 목록을 돌려준다"""
    sheets = pd.read_excel(path, sheet_name=None, header=2, dtype=object)  # 맨 위 두 줄은 제목과 빈 줄
    raw = pd.concat([df.assign(시트=int(name)) for name, df in sheets.items()], ignore_index=True)
    problems = []

    # 내용까지 같으면 붙여 넣기 실수라 지우고, 번호만 같고 내용이 다르면 어느 쪽이 맞는지 몰라서 보고한다
    same_no = raw.duplicated(subset="접수번호")
    for as_no in raw.loc[same_no & ~raw.duplicated(), "접수번호"]:
        problems.append({"as_no": as_no, "column": "접수번호", "value": as_no, "reason": "번호가 같은데 내용이 다름"})
    deduped = raw[~same_no]

    def field(as_no, column, parse, *args):
        try:
            return parse(*args)
        except ValueError as e:
            problems.append({"as_no": as_no, "column": column, "value": str(args[0]), "reason": str(e)})
            return None

    rows = []
    for _, r in deduped.iterrows():
        no = r["접수번호"]
        reported = field(no, "접수일", parse_date, r["접수일"], r["시트"])
        name, city = field(no, "고객 이름", parse_customer, r["고객 이름"]) or (None, None)
        phone, last4 = field(no, "연락처", parse_phone, r["연락처"]) or (None, None)
        rows.append({
            "as_no": no,
            "reported": reported,
            "channel": field(no, "접수 경로", parse_channel, r["접수 경로"]),
            "ticket_id": field(no, "상담 번호", parse_number, r["상담 번호"]),
            "order_id": field(no, "주문 번호", parse_number, r["주문 번호"]),
            "customer_name": name,
            "customer_city": city,
            "phone": phone,
            "phone_last4": last4,
            "product_text": str(r["상품"]).strip(),  # 어느 상품인지는 링킹에서 찾는다
            "issue": field(no, "증상", lookup(ISSUES), r["증상"]),
            "decision": field(no, "처리", lookup(DECISIONS), r["처리"]),
            "handled": field(no, "처리일", parse_date, r["처리일"], r["시트"], reported),
            "note": None if pd.isna(r["비고"]) else r["비고"],
            "note_kind": note_kind(r["비고"]),
        })

    # None 이 섞이면 DataFrame 이 다시 소수로 바꿔서, 빈칸을 허용하는 정수 타입으로 고정한다
    records = pd.DataFrame(rows).astype({"ticket_id": "Int64", "order_id": "Int64"})
    for r in records.itertuples():
        if r.reported and r.handled and r.handled < r.reported:
            problems.append({"as_no": r.as_no, "column": "처리일", "value": str(r.handled), "reason": "접수일보다 앞섬"})
    return records, raw, problems


if __name__ == "__main__":
    records, raw, problems = clean()
    print(f"엑셀 {len(raw)}행 → 중복 지우고 {len(records)}건, 고치지 못한 칸 {len(problems)}개")
    for p in problems:
        print(f"  {p['as_no']}  {p['column']}  {p['value']!r}  {p['reason']}")
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(records.head(8).to_string())
