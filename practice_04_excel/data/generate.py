"""AS 처리 내역 엑셀(excel/as_records.xlsx)과 채점용 정답(answers.json)을 만든다

상담원이 손으로 채운 엑셀을 흉내 낸다. 실습 1 주문, 실습 2 상담, 실습 3 보증 정책을 읽어
정책대로라면 어떻게 처리해야 했는지 계산하고, 일부는 일부러 다르게 처리한 것으로 적는다.
  1. 상담 게시판에서 넘어온 AS 와, 받은 지 1~24개월 지나 전화로 들어온 AS 를 합쳐 200건
  2. 정책과 다른 처리 15건: 기간 지남 5, 처리 종류 다름 3, 판 잘못 적용 3, 부당 거절 4
  3. 기간 지남, 처리 종류 다름은 비고에 '응대 주의' 가 적힌 고객에게 몰려 있다
  4. 날짜 형식 섞임, 상품 이름 오타, 빈 주문 번호, 빈 연락처, 같은 건을 두 번 붙여 넣은 행
받은 날은 주문의 배송 완료일(실습 1 03_enrich.sql)로 본다
"""
import io
import json
import os
import random
import re
import zipfile
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from openpyxl import Workbook
from openpyxl.styles import Font

random.seed(4)

DATA_DIR = Path(__file__).parent
POLICY_ANSWERS = DATA_DIR.parents[1] / "practice_03_pdf" / "data" / "answers.json"
TODAY = date(2026, 11, 22)
N_RECORDS = 200
VIOLATIONS = {"기간 지남": 5, "처리 종류 다름": 3, "판 잘못 적용": 3, "부당 거절": 4}

# 보증 정책 PDF 표의 '처리' 칸. answers.json 에는 기간만 있어서 여기 따로 적는다
REMEDY = {
    ("텐트", "방수 불량"): "교환", ("텐트", "지퍼 고장"): "수리", ("침낭", "지퍼 고장"): "수리",
    ("캠핑의자", "프레임 휨"): "교환", ("랜턴", "점등 불량"): "교환",
    ("프라이팬", "코팅 벗겨짐"): "교환", ("냄비", "코팅 벗겨짐"): "교환",
    ("프라이팬", "손잡이 흔들림"): "수리", ("냄비", "손잡이 흔들림"): "수리",
    ("요가매트", "표면 들뜸"): "교환", ("덤벨", "코팅 벗겨짐"): "교환",
    ("공통", "파손"): "교환", ("공통", "구성품 누락"): "구성품 발송",
}
# 전화 AS 는 받은 지 몇 달 지나 들어오니, 상품마다 기간이 정해진 불만만 고른다
PHONE_ISSUES = {sub: [i for (s, i) in REMEDY if s == sub] for (sub, _) in REMEDY if sub != "공통"}

SYMPTOMS = {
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
DECISION_TEXT = {
    "교환": ["교환", "교환 완료", "새 상품 발송"],
    "수리": ["수리", "무상수리", "수리 접수"],
    "환불": ["환불", "환불(카드취소)", "전액 환불"],
    "거절": ["거절", "거절 - 기간 경과", "보증 불가 안내"],
    "구성품 발송": ["구성품 발송", "부품 재발송"],
}
ATTENTION_NOTES = ["응대 주의", "고성", "욕설 있음, 응대 주의", "블랙컨슈머 의심", "상급자 연결 요구"]
MANNER_NOTES = ["매너 좋음", "친절하심", "감사 인사 남김"]
OTHER_NOTES = ["사진 받음", "회수 완료", "재방문"]
TYPO = {
    "코베아": "코베야", "스노우피크": "스노우픽", "콜맨": "콜멘", "베어본즈": "베어본스", "노르디스크": "노르디스코",
    "헬리녹스": "핼리녹스", "테팔": "태팔", "해피콜": "해피꼴", "휘슬러": "휘슬라", "실리트": "실릿",
    "테라로사": "테라로싸", "커피리브레": "커피리브래", "프릳츠": "프리츠", "네스프레소": "네스프래소",
    "일리": "illy", "돌체구스토": "돌체구스또", "하리오": "하리요", "칼리타": "칼리따", "멜리타": "멜리따",
    "만두카": "만듀카", "나이키": "나이끼", "룰루레몬": "룰루래몬", "반석": "반석스포츠", "아이언맥스": "아이언멕스",
}
COLUMNS = ["접수번호", "접수일", "접수 경로", "상담 번호", "주문 번호", "고객 이름", "연락처", "상품", "증상", "처리", "처리일",
           "비고"]


def connect():
    load_dotenv()
    dsn = (f"host={os.environ['PG_HOST']} port={os.environ['PG_PORT']} user={os.environ['PG_USER']} "
           f"password={os.environ['PG_PASSWORD']} dbname={os.environ['PG_DB']}")
    return psycopg.connect(dsn)


def fetch():
    with connect() as conn:
        tickets = conn.execute("""
            SELECT tk.id, tk.customer_id, tk.created_at, tl.product_id, tl.issue
            FROM tickets tk JOIN ticket_labels tl ON tl.ticket_id = tk.id ORDER BY tk.id
        """).fetchall()
        deliveries = conn.execute("""
            SELECT o.id, o.customer_id, o.delivered_at, oi.product_id
            FROM orders o JOIN order_items oi ON oi.order_id = o.id
            WHERE o.status = 'delivered' ORDER BY o.delivered_at, oi.product_id
        """).fetchall()
        products = {r[0]: r[1:] for r in conn.execute("""
            SELECT p.id, p.name, p.brand, c.name FROM products p JOIN categories c ON c.id = p.category_id
        """).fetchall()}
        customers = {r[0]: r[1:] for r in conn.execute("SELECT id, name, city, phone FROM customers").fetchall()}
    return tickets, deliveries, products, customers


def load_policies():
    policies = json.loads(POLICY_ANSWERS.read_text())["policies"]
    return {year: {"effective": date.fromisoformat(p["effective"]), "repeat_refund": p["repeat_refund"],
                   "rules": {(r["product_type"], r["problem"]): (r["period_months"], r["period_days"]) for r in p["rules"]}}
            for year, p in policies.items()}


POLICIES = load_policies()


def add_months(d, n):
    y, m = divmod(d.month - 1 + n, 12)
    year, month = d.year + y, m + 1
    days_in_month = (date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(d.day, days_in_month))


def version_for(received):
    """신고한 날이 아니라 받은 날 시행 중이던 판 (정책 1.3)"""
    return max((y for y, p in POLICIES.items() if p["effective"] <= received), key=lambda y: POLICIES[y]["effective"])


def decide(year, sub, issue, received, reported, nth):
    """그 판의 정책대로라면 해야 했던 처리"""
    rules = POLICIES[year]["rules"]
    months, days = rules.get((sub, issue), (None, None))
    if months is None and days is None:
        # '제6장 공통 기준' 처럼 상품 칸에 기간이 없으면 공통 규칙을 따른다
        months, days = rules[("공통", issue)]
    # 받은 날을 1일째로 센다 (정책 6.1)
    within = reported <= add_months(received, months) if months else (reported - received).days + 1 <= days
    if not within:
        return "거절"
    if remedy(sub, issue) == "교환" and POLICIES[year]["repeat_refund"] and nth >= 3:
        return "환불"
    return remedy(sub, issue)


def remedy(sub, issue):
    return REMEDY.get((sub, issue)) or REMEDY[("공통", issue)]


def record(source, ticket_id, order_id, customer_id, product_id, issue, delivered_at, reported):
    # 정책 1.2 의 '받은 날' 은 배송 완료 기록으로 확인한다
    return {"source": source, "ticket_id": ticket_id, "order_id": order_id, "customer_id": customer_id,
            "product_id": product_id, "issue": issue, "received": delivered_at.date(), "reported": reported}


def board_records(tickets, delivered):
    rows = []
    for ticket_id, customer_id, created_at, product_id, issue in tickets:
        if issue == "배송 지연":  # 배송비를 돌려주는 일이라 AS 로 넘어가지 않는다
            continue
        orders = [(o, at) for o, at in delivered[(customer_id, product_id)] if at.date() <= created_at.date()]
        if not orders:  # 취소된 주문이나 받기 전 상담. 실습 2 데이터의 오류라 AS 로 넘기지 않는다
            continue
        order_id, delivered_at = orders[-1]
        rows.append(record("게시판", ticket_id, order_id, customer_id, product_id, issue, delivered_at, created_at.date()))
    return rows


def phone_records(n, deliveries, products):
    pool = [d for d in deliveries if products[d[3]][2] in PHONE_ISSUES and d[2].date() + timedelta(days=31) <= TODAY]
    rows = []

    # 판 차이가 답을 바꾸는 건이 우연에 맡겨지지 않게, 2025판 대상 텐트를 받은 지 1~2년 사이에 신고한 건을 먼저 넣는다
    old_tents = [d for d in pool if products[d[3]][2] == "텐트"
                 and d[2].date() < POLICIES["2026"]["effective"]
                 and add_months(d[2].date(), 12) + timedelta(days=1) <= TODAY]
    for order_id, customer_id, delivered_at, product_id in random.sample(old_tents, VIOLATIONS["판 잘못 적용"]):
        received = delivered_at.date()
        first, last = add_months(received, 12) + timedelta(days=1), min(add_months(received, 24), TODAY)
        reported = first + timedelta(days=random.randint(0, (last - first).days))
        rows.append(record("전화", None, order_id, customer_id, product_id, "방수 불량", delivered_at, reported))

    weights = [3 if products[d[3]][2] == "텐트" else 1 for d in pool]
    for order_id, customer_id, delivered_at, product_id in random.choices(pool, weights=weights, k=n - len(rows)):
        received = delivered_at.date()
        gap = random.randint(31, min(730, (TODAY - received).days))
        issue = random.choice(PHONE_ISSUES[products[product_id][2]])
        rows.append(record("전화", None, order_id, customer_id, product_id, issue, delivered_at, received + timedelta(days=gap)))
    return rows


def judge(rows, products):
    """판, 같은 신고 몇 번째인지, 정책대로라면 해야 했던 처리를 붙인다"""
    rows.sort(key=lambda r: (r["reported"], r["source"], r["ticket_id"] or 0, r["customer_id"], r["product_id"]))
    seen = Counter()
    for r in rows:
        seen[(r["customer_id"], r["product_id"], r["issue"])] += 1
        r["nth"] = seen[(r["customer_id"], r["product_id"], r["issue"])]
        r["product_type"] = products[r["product_id"]][2]
        r["version"] = version_for(r["received"])
        r["expected"] = decide(r["version"], r["product_type"], r["issue"], r["received"], r["reported"], r["nth"])
        r["recorded"], r["violation"] = r["expected"], None


def other_version(r):
    return next(y for y in POLICIES if y != r["version"])


def plant_violations(rows):
    """정책과 다른 처리를 심고, 그중 고객에게 더 해 준 쪽을 받은 고객을 '응대 주의' 로 돌려준다"""
    def pick(kind, cond):
        pool = [r for r in rows if r["violation"] is None and cond(r)]
        if len(pool) < VIOLATIONS[kind]:
            raise RuntimeError(f"{kind} 후보가 {len(pool)}건뿐이라 {VIOLATIONS[kind]}건을 심을 수 없다")
        chosen = random.sample(pool, VIOLATIONS[kind])
        for r in chosen:
            r["violation"] = kind
        return chosen

    def other_decision(r):
        return decide(other_version(r), r["product_type"], r["issue"], r["received"], r["reported"], r["nth"])

    # 판 잘못 적용은 phone_records 가 미리 넣은 후보를 '기간 지남' 에 뺏기지 않게 먼저 고른다
    for r in pick("판 잘못 적용", lambda r: other_decision(r) != r["expected"]):
        r["recorded"] = other_decision(r)
    for r in pick("부당 거절", lambda r: r["expected"] != "거절"):
        r["recorded"] = "거절"
    others = {r["customer_id"] for r in rows if r["violation"]}

    for r in pick("기간 지남", lambda r: r["expected"] == "거절" and r["customer_id"] not in others):
        r["recorded"] = random.choice([remedy(r["product_type"], r["issue"]), "환불"])
    for r in pick("처리 종류 다름", lambda r: r["expected"] == "수리" and r["customer_id"] not in others):
        r["recorded"] = "환불"
    attention = {r["customer_id"] for r in rows if r["violation"] in ("기간 지남", "처리 종류 다름")}

    # 응대 주의인데 정책대로 처리받은 고객도 있어야 '몰려 있다' 를 비율로 따질 수 있다
    clean = sorted({r["customer_id"] for r in rows} - {r["customer_id"] for r in rows if r["violation"]})
    return attention | set(random.sample(clean, 3))


def add_notes(rows, attention):
    manners = set(random.sample(sorted({r["customer_id"] for r in rows} - attention), 15))
    noted = set()
    for r in rows:
        c = r["customer_id"]
        if c in attention and (r["violation"] or c not in noted or random.random() < 0.5):
            r["note_kind"], r["note"] = "응대 주의", random.choice(ATTENTION_NOTES)
            noted.add(c)
        elif c in manners and random.random() < 0.6:
            r["note_kind"], r["note"] = "매너 좋음", random.choice(MANNER_NOTES)
        else:
            r["note_kind"], r["note"] = None, random.choice(OTHER_NOTES) if random.random() < 0.15 else ""
        r["handled"] = min(r["reported"] + timedelta(days=random.randint(0, 5)), TODAY)


def messy_date(d):
    if random.random() < 0.6:
        return d  # 진짜 날짜 칸
    return random.choice([f"{d.year}.{d.month}.{d.day}", f"{d:%y}.{d.month}.{d.day}",
                          f"{d.month}월 {d.day}일", f"{d:%Y/%m/%d}"])


def messy_order(order_id, source):
    if random.random() < (0.3 if source == "전화" else 0.1):  # 전화로 거는 고객은 주문 번호를 모르는 경우가 많다
        return None
    return random.choices([order_id, f"#{order_id}", f"{order_id}번"], [70, 15, 15])[0]


def messy_name(name, city):
    return random.choices([name, f"{name} 고객님", f"{name}({city})"], [80, 10, 10])[0]


def messy_phone(phone):
    # 상담원은 보통 본인 확인한 번호를 적지만, 빠뜨리거나 뒷자리만 적기도 한다
    return random.choices([phone, phone.replace("-", ""), f"뒷자리 {phone[-4:]}", None], [60, 15, 10, 15])[0]


def messy_product(name, brand, sub):
    r = random.random()
    if r < 0.65:
        return name
    if r < 0.80:
        return name.replace(" ", "")
    if r < 0.90:
        return name.replace(brand, TYPO[brand], 1)
    if r < 0.95:
        return name.removesuffix(f" {sub}")
    return name.removeprefix(f"{brand} ")


def to_cells(r, products, customers):
    name, brand, sub = products[r["product_id"]]
    customer_name, city, phone = customers[r["customer_id"]]
    return [r["as_no"], messy_date(r["reported"]), r["source"], r["ticket_id"], messy_order(r["order_id"], r["source"]),
            messy_name(customer_name, city), messy_phone(phone), messy_product(name, brand, sub),
            random.choice(SYMPTOMS[r["issue"]]),
            random.choice(DECISION_TEXT[r["recorded"]]), messy_date(r["handled"]) if random.random() < 0.3 else r["handled"],
            r["note"]]


def save_stable(wb, path):
    """내용이 같으면 바이트도 같게 저장한다. 저장 시각이 들어가면 build 해시가 매번 바뀐다"""
    buf = io.BytesIO()
    wb.save(buf)
    with zipfile.ZipFile(buf) as src, zipfile.ZipFile(path, "w") as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "docProps/core.xml":
                data = re.sub(rb"(<dcterms:modified[^>]*>)[^<]*", rb"\g<1>2026-01-01T00:00:00Z", data)
            dst.writestr(zipfile.ZipInfo(info.filename, date_time=(1980, 1, 1, 0, 0, 0)), data,
                         compress_type=zipfile.ZIP_DEFLATED)


def write_xlsx(rows, products, customers, path):
    wb = Workbook()
    wb.remove(wb.active)
    wb.properties.created = datetime(2026, 1, 1)
    duplicated = {r["as_no"] for r in random.sample(rows, 3)}
    for year in sorted({r["reported"].year for r in rows}):
        ws = wb.create_sheet(str(year))
        # 사람이 보려고 만든 엑셀이라 맨 위에 제목이 있고 표는 3행부터 시작한다
        ws.append([f"{year}년 AS 처리 내역 (고객품질팀)"])
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(COLUMNS))
        ws["A1"].font = Font(bold=True, size=13)
        ws.append([])
        ws.append(COLUMNS)
        for cell in ws[3]:
            cell.font = Font(bold=True)
        for r in (r for r in rows if r["reported"].year == year):
            cells = to_cells(r, products, customers)
            ws.append(cells)
            if r["as_no"] in duplicated:  # 같은 건을 두 번 붙여 넣은 실수
                ws.append(cells)
        for row in ws.iter_rows(min_row=4):
            for cell in row:
                if isinstance(cell.value, date):
                    cell.number_format = "yyyy-mm-dd"
        for col, width in zip("ABCDEFGHIJKL", [14, 12, 9, 9, 9, 16, 15, 24, 14, 16, 12, 22]):
            ws.column_dimensions[col].width = width
    save_stable(wb, path)
    return sorted(duplicated)


def main():
    tickets, deliveries, products, customers = fetch()
    delivered = defaultdict(list)
    for order_id, customer_id, delivered_at, product_id in deliveries:
        delivered[(customer_id, product_id)].append((order_id, delivered_at))

    board = board_records(tickets, delivered)
    rows = board + phone_records(N_RECORDS - len(board), deliveries, products)
    judge(rows, products)
    attention = plant_violations(rows)
    add_notes(rows, attention)
    numbers = Counter()
    for r in rows:
        numbers[r["reported"].year] += 1
        r["as_no"] = f"AS-{r['reported'].year}-{numbers[r['reported'].year]:04d}"

    (DATA_DIR / "excel").mkdir(exist_ok=True)
    duplicated = write_xlsx(rows, products, customers, DATA_DIR / "excel" / "as_records.xlsx")
    answers = {
        "today": TODAY.isoformat(),
        "records": [{k: (v.isoformat() if isinstance(v, date) else v) for k, v in r.items() if k not in ("note", "handled")}
                    for r in rows],
        "duplicated": duplicated,
        "attention_customers": sorted(attention),
    }
    (DATA_DIR / "answers.json").write_text(json.dumps(answers, ensure_ascii=False, indent=2))

    print(f"AS {len(rows)}건 (게시판 {len(board)}, 전화 {len(rows) - len(board)}), 중복 행 {len(duplicated)}")
    print("판", dict(Counter(r["version"] for r in rows)))
    print("정책대로 처리", dict(Counter(r["expected"] for r in rows)))
    print("정책과 다른 처리", dict(Counter(r["violation"] for r in rows if r["violation"])))
    flagged = {r["customer_id"] for r in rows if r["note_kind"] == "응대 주의"}
    for label, group in [("응대 주의 고객", flagged), ("나머지 고객", {r["customer_id"] for r in rows} - flagged)]:
        mine = [r for r in rows if r["customer_id"] in group]
        print(f"{label} {len(group)}명, AS {len(mine)}건 중 정책과 다른 처리 {sum(1 for r in mine if r['violation'])}건")


if __name__ == "__main__":
    main()
