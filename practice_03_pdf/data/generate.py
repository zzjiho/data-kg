"""
pdf 생성을 한다.
보증 정책 2개 판과 텐트 사용설명서 10종을 PDF로, 채점용 정답을 answers.json으로 만든다"""
import json
import os
import random
from datetime import date
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from reportlab import rl_config
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

random.seed(3)
# 만든 시각이 PDF 에 들어가면 다시 만들 때마다 해시가 바뀌어 build 가 내용이 같은 문서도 다시 넣는다
rl_config.invariant = 1

# 이미지가 아닌 CID 폰트로 써야 PDF에서 한글 텍스트를 다시 뽑을 수 있다
FONT = "HYGothic-Medium"
pdfmetrics.registerFont(UnicodeCIDFont(FONT))

OUT_DIR = Path(__file__).parent / "pdfs"
COMPANY = "주식회사 캠프앤쿡"
CS_PHONE = "1588-0000"

TITLE = ParagraphStyle("title", fontName=FONT, fontSize=20, leading=28, spaceAfter=12)
H1 = ParagraphStyle("h1", fontName=FONT, fontSize=14, leading=20, spaceBefore=6, spaceAfter=8)
H2 = ParagraphStyle("h2", fontName=FONT, fontSize=11, leading=16, spaceBefore=8, spaceAfter=4)
BODY = ParagraphStyle("body", fontName=FONT, fontSize=9.5, leading=15, spaceAfter=4)
CELL = ParagraphStyle("cell", fontName=FONT, fontSize=8.5, leading=12)

# 2025판에서 2026판으로 바뀐 값. 개정 이력 표와 answers.json도 여기서 만든다
VERSIONS = {
    "2025": {"effective": date(2025, 1, 1), "doc_no": "WP-2025-01", "tent_waterproof_months": 12,
             "coating_months": 24, "damage_days": 7, "repeat_refund": False},
    "2026": {"effective": date(2026, 3, 1), "doc_no": "WP-2026-01", "tent_waterproof_months": 24,
             "coating_months": 18, "damage_days": 10, "repeat_refund": True},
}


def table(rows, widths):
    data = [[Paragraph(str(c), CELL) for c in row] for row in rows]
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeeeee")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return t


def header_footer(header, footer):
    def draw(canvas, doc):
        canvas.saveState()
        canvas.setFont(FONT, 8)
        canvas.setFillColor(colors.grey)
        canvas.drawString(40, A4[1] - 30, header)
        canvas.drawString(40, 25, f"{footer} · {doc.page}쪽")
        canvas.drawRightString(A4[0] - 40, 25, f"고객센터 {CS_PHONE}")
        canvas.restoreState()
    return draw


def months(n):
    return f"{n // 12}년" if n % 12 == 0 else f"{n}개월"


def policy_story(year, v):
    s = [
        Spacer(1, 160),
        Paragraph("캠핑·주방·커피·운동 용품 보증 정책", TITLE),
        Paragraph(f"{year}년판", H1),
        Paragraph(f"시행일: {v['effective']:%Y년 %m월 %d일}", BODY),
        Paragraph(f"문서 번호: {v['doc_no']}", BODY),
        Paragraph(f"발행: {COMPANY} 고객품질팀", BODY),
        PageBreak(),

        Paragraph("제1장 총칙", H1),
        Paragraph("1.1 목적", H2),
        Paragraph(f"이 정책은 {COMPANY}가 판매하는 상품에 결함이 있을 때 고객이 받을 수 있는 교환, 수리, 환불의 "
                  "범위와 기간을 정한다. 상담원은 고객 문의를 처리할 때 이 정책을 기준으로 판단한다.", BODY),
        Paragraph("1.2 용어", H2),
        table([
            ["용어", "뜻"],
            ["받은 날", "고객이 상품을 실제로 받은 날. 배송 완료 기록으로 확인하며, 기록이 없으면 주문일에 3일을 더한 날로 본다."],
            ["무상 교환", "같은 상품으로 바꿔 준다. 같은 상품이 없으면 같은 값의 다른 상품이나 환불 중 고객이 고른다."],
            ["무상 수리", "고장 난 부분을 고쳐 준다. 수리가 불가능하면 무상 교환한다."],
            ["보증 기간", "받은 날부터 신고한 날까지의 기간. 신고한 날은 상담 게시판에 글을 올린 날이다."],
        ], [90, 370]),
        Paragraph("1.3 적용 기준", H2),
        Paragraph(f"이 판은 {v['effective']:%Y년 %m월 %d일} 이후에 받은 상품에 적용한다. 그 전에 받은 상품은 "
                  "받은 날 당시 시행 중이던 판을 따른다. 신고한 날이 아니라 받은 날을 기준으로 판을 고른다는 점에 주의한다.", BODY),
        PageBreak(),

        Paragraph("제2장 캠핑 용품", H1),
        Paragraph("캠핑 용품은 텐트, 침낭, 캠핑의자, 랜턴을 말한다. 야외에서 쓰는 상품이라 사용 환경에 따른 손상이 많아, "
                  "결함과 사용 중 손상을 나누어 판단한다.", BODY),
        table([
            ["상품", "불만", "보증 기간", "처리"],
            ["텐트", "방수 불량", months(v["tent_waterproof_months"]), "무상 교환. 이음새 누수와 바닥 침수를 모두 포함한다."],
            ["텐트", "지퍼 고장", "6개월", "무상 수리"],
            ["침낭", "지퍼 고장", "6개월", "무상 수리"],
            ["캠핑의자", "프레임 휨", "1년", "무상 교환. 권장 하중(120kg)을 넘겨 쓴 경우는 제외"],
            ["랜턴", "점등 불량", "1년", "무상 교환. 배터리는 소모품이라 제외"],
        ], [60, 70, 60, 270]),
        Paragraph("2.1 보증 제외", H2),
        Paragraph("텐트를 세탁기로 빨았거나 방수 코팅제를 임의로 바른 경우, 방수 불량 보증을 받을 수 없다. "
                  "제품 사용설명서에 적힌 방수 등급을 넘는 비(시간당 30mm 이상의 폭우가 2시간 넘게 이어지는 경우)에서 "
                  "생긴 누수는 결함이 아니라 사양 한계로 본다.", BODY),
        Paragraph("침낭 충전재가 한쪽으로 뭉치는 현상은 사용에 따른 자연스러운 변화로 보아 보증 대상이 아니다.", BODY),
        PageBreak(),

        Paragraph("제3장 주방 용품", H1),
        Paragraph("주방 용품은 프라이팬과 냄비를 말한다.", BODY),
        table([
            ["상품", "불만", "보증 기간", "처리"],
            ["프라이팬", "코팅 벗겨짐", months(v["coating_months"]), "무상 교환"],
            ["냄비", "코팅 벗겨짐", months(v["coating_months"]), "무상 교환"],
            ["프라이팬, 냄비", "손잡이 흔들림", "1년", "무상 수리"],
        ], [80, 80, 60, 240]),
        Paragraph("3.1 판단 기준", H2),
        Paragraph("음식이 바닥에 계속 눌어붙는 현상도 코팅 손상으로 본다. 금속 수세미로 닦았거나 빈 팬을 오래 가열해 "
                  "코팅이 손상된 경우에는 보증이 적용되지 않는다. 상담원은 사용 방법을 먼저 묻고 판단한다.", BODY),
        PageBreak(),

        Paragraph("제4장 커피 용품", H1),
        Paragraph("커피 용품은 원두, 캡슐, 드리퍼를 말한다. 원두와 캡슐은 식품이라 개봉한 뒤에는 교환과 환불이 되지 않는다.", BODY),
        table([
            ["상품", "불만", "보증 기간", "처리"],
            ["원두, 캡슐", "변질", "유통기한 안", "미개봉 상품만 교환"],
            ["드리퍼", "파손", "제6장 공통 기준", "배송 중 파손만 교환"],
        ], [80, 80, 90, 210]),
        PageBreak(),

        Paragraph("제5장 운동 용품", H1),
        Paragraph("운동 용품은 요가매트와 덤벨을 말한다.", BODY),
        table([
            ["상품", "불만", "보증 기간", "처리"],
            ["요가매트", "표면 들뜸", "6개월", "무상 교환"],
            ["덤벨", "코팅 벗겨짐", "1년", "무상 교환. 바닥에 떨어뜨려 생긴 손상은 제외"],
        ], [80, 80, 60, 240]),
        PageBreak(),

        Paragraph("제6장 모든 상품 공통", H1),
        table([
            ["불만", "신고 기한", "처리"],
            ["파손 (배송 중)", f"받은 날부터 {v['damage_days']}일", f"사진과 함께 신고하면 교환. {v['damage_days']}일이 지나면 사용 중 파손으로 본다."],
            ["구성품 누락", "받은 날부터 14일", "빠진 구성품을 보내 준다."],
            ["배송 지연", "주문일부터 7일", "배송비를 돌려준다. 14일이 지나면 고객이 주문을 취소할 수 있다."],
        ], [100, 110, 250]),
        Paragraph("6.1 기간 계산", H2),
        Paragraph("공통 기준의 기한은 날짜로 센다. 받은 날을 1일째로 본다. 예를 들어 1일에 받은 상품의 7일 기한은 7일까지다.", BODY),
        PageBreak(),

        Paragraph("제7장 신고와 처리", H1),
        Paragraph("7.1 신고 방법", H2),
        Paragraph("고객센터 상담 게시판에 주문 번호, 상품 이름, 증상을 적어 신고한다. 사진이 있으면 함께 올린다.", BODY),
        Paragraph("7.2 처리 기간", H2),
        Paragraph("신고를 받은 날부터 영업일 3일 안에 처리 방법을 안내한다. 교환 상품은 회수가 끝난 뒤 보낸다.", BODY),
    ]
    if v["repeat_refund"]:
        s += [
            Paragraph("7.3 반복 신고", H2),
            Paragraph("같은 상품으로 같은 불만을 세 번 이상 신고한 고객에게는 교환 대신 전액 환불을 제안한다. "
                      "이전 신고 횟수는 상담 이력으로 확인한다.", BODY),
        ]
    if year == "2026":
        prev = VERSIONS["2025"]
        s += [
            PageBreak(),
            Paragraph("부록. 개정 이력", H1),
            table([
                ["항목", "2025년판", "2026년판"],
                ["텐트 방수 불량 보증", months(prev["tent_waterproof_months"]), months(v["tent_waterproof_months"])],
                ["프라이팬, 냄비 코팅 벗겨짐 보증", months(prev["coating_months"]), months(v["coating_months"])],
                ["배송 중 파손 신고 기한", f"{prev['damage_days']}일", f"{v['damage_days']}일"],
                ["반복 신고 전액 환불", "없음", "3회 이상이면 제안 (7.3)"],
            ], [180, 140, 140]),
        ]
    return s


def policy_answers(v):
    """그래프에 들어가야 할 판별 보증 규칙"""
    # PDF 표가 아니라 그래프 모양으로 적는다. '프라이팬, 냄비' 한 줄은 둘로 나누고 '파손 (배송 중)' 은 파손으로
    rules = [
        ("텐트", "방수 불량", v["tent_waterproof_months"], None),
        ("텐트", "지퍼 고장", 6, None),
        ("침낭", "지퍼 고장", 6, None),
        ("캠핑의자", "프레임 휨", 12, None),
        ("랜턴", "점등 불량", 12, None),
        ("프라이팬", "코팅 벗겨짐", v["coating_months"], None),
        ("냄비", "코팅 벗겨짐", v["coating_months"], None),
        ("프라이팬", "손잡이 흔들림", 12, None),
        ("냄비", "손잡이 흔들림", 12, None),
        # 기간이 '유통기한 안', '제6장 공통 기준' 처럼 숫자가 아니라 규칙이 있는지만 본다
        ("원두", "변질", None, None),
        ("캡슐", "변질", None, None),
        ("드리퍼", "파손", None, None),
        ("요가매트", "표면 들뜸", 6, None),
        ("덤벨", "코팅 벗겨짐", 12, None),
        ("공통", "파손", None, v["damage_days"]),
        ("공통", "구성품 누락", None, 14),
        ("공통", "배송 지연", None, 7),
    ]
    return [{"product_type": t, "problem": p, "period_months": m, "period_days": d} for t, p, m, d in rules]


def tent_spec(product_id, brand, name):
    variant = name.split()[1]
    capacity = {"미니": 2, "에어": 2, "스탠다드": 3, "클래식": 3, "프로": 4, "플러스": 4, "맥스": 6}[variant]
    fly_range = {"콜맨": (1500, 3000), "코베아": (2000, 4000), "스노우피크": (1800, 5000)}[brand]
    fly = random.randrange(fly_range[0], fly_range[1] + 1, 500)
    return {
        "product_id": product_id,
        "name": name,
        "model_no": f"{dict(콜맨='CM', 코베아='KV', 스노우피크='SP')[brand]}-T{product_id:03d}",
        "capacity": capacity,
        "weight_kg": round(random.uniform(1.4, 1.8) * capacity + 0.5, 1),
        "fly_waterproof_mm": fly,
        "floor_waterproof_mm": fly + random.randrange(1000, 3001, 500),
        "fly_material": random.choice(["75D 폴리에스터 PU 코팅", "68D 폴리에스터 실리콘 코팅", "40D 나일론 립스탑"]),
        "floor_material": random.choice(["210D 옥스포드 PU 코팅", "150D 폴리에스터 PU 코팅"]),
        "pole": random.choice(["알루미늄 7001", "두랄루민 DAC", "스틸 19mm"]),
        "setup_minutes": random.randrange(10, 26, 5),
    }


def manual_story(brand, spec):
    s = [
        Paragraph(f"{spec['name']} 사용설명서", TITLE),
        Paragraph(f"모델 번호 {spec['model_no']}", BODY),
        Paragraph("제품을 쓰기 전에 이 설명서를 끝까지 읽어 주세요. 설명서를 따르지 않아 생긴 손상은 보증을 받을 수 없습니다.", BODY),
        Paragraph("1. 제품 사양", H1),
        table([
            ["항목", "사양"],
            ["수용 인원", f"{spec['capacity']}인"],
            ["무게", f"{spec['weight_kg']}kg"],
            ["플라이", f"{spec['fly_material']}, 방수 등급 {spec['fly_waterproof_mm']:,}mm"],
            ["바닥", f"{spec['floor_material']}, 방수 등급 {spec['floor_waterproof_mm']:,}mm"],
            ["폴", spec["pole"]],
            ["설치 시간", f"성인 2명 기준 약 {spec['setup_minutes']}분"],
        ], [100, 360]),
        Paragraph("방수 등급은 원단 위에 물기둥을 세웠을 때 물이 스미지 않고 버티는 높이다. 숫자가 클수록 비에 강하다.", BODY),
        PageBreak(),

        Paragraph("2. 구성품", H1),
        table([
            ["구성품", "수량"],
            ["이너 텐트", "1"], ["플라이", "1"], ["메인 폴", "2" if spec["capacity"] <= 3 else "3"],
            ["펙", str(8 + spec["capacity"] * 2)], ["스트링", "6"], ["수납 가방", "1"],
        ], [300, 160]),
        Paragraph("구성품이 빠져 있으면 받은 날부터 14일 안에 고객센터로 알려 주세요.", BODY),
        Paragraph("3. 설치 방법", H1),
        Paragraph("① 평평하고 물이 고이지 않는 자리를 고르고 그라운드시트를 깝니다.", BODY),
        Paragraph("② 이너 텐트를 펼치고 네 모서리를 펙으로 고정합니다.", BODY),
        Paragraph("③ 메인 폴을 이너 텐트의 슬리브에 끼워 세웁니다.", BODY),
        Paragraph("④ 플라이를 덮고 버클을 채운 뒤 스트링을 당겨 팽팽하게 고정합니다.", BODY),
        PageBreak(),

        Paragraph("4. 관리와 보관", H1),
        Paragraph("세탁기로 빨지 마세요. 심실링 테이프가 떨어져 방수 기능이 사라지며, 보증 정책에 따라 방수 불량 보증을 받을 수 없습니다.", BODY),
        Paragraph("방수 코팅제를 임의로 바르지 마세요. 원단의 코팅과 반응해 오히려 누수가 생길 수 있고, 이 경우에도 보증이 적용되지 않습니다.", BODY),
        Paragraph("사용 뒤에는 그늘에서 완전히 말려 보관하세요. 젖은 채로 접어 두면 곰팡이와 코팅 손상이 생깁니다.", BODY),
    ]
    if spec["fly_waterproof_mm"] < 2000:
        s.append(Paragraph(f"이 제품의 플라이 방수 등급({spec['fly_waterproof_mm']:,}mm)은 가벼운 비를 기준으로 합니다. "
                           "폭우가 2시간 넘게 이어지면 플라이 표면에 물이 스밀 수 있으며, 이는 결함이 아니라 사양 한계입니다.", BODY))
    s += [
        PageBreak(),
        Paragraph("5. 문제 해결", H1),
        table([
            ["증상", "원인", "조치"],
            ["이음새로 물이 샌다", "심실링 테이프 들뜸", "보증 기간 안이면 고객센터에 방수 불량으로 신고"],
            ["바닥이 젖는다", "그라운드시트를 안 깔았거나 물이 고이는 자리", "그라운드시트를 깔고 높은 자리에 다시 설치. 그래도 젖으면 방수 불량으로 신고"],
            ["지퍼가 안 닫힌다", "슬라이더가 벌어짐", "펜치로 슬라이더를 살짝 조인다. 그래도 안 되면 지퍼 고장으로 신고"],
            ["폴이 휘었다", "강풍", "사용 중 파손이라 유상 수리"],
        ], [110, 150, 200]),
        Paragraph("6. 보증 안내", H1),
        Paragraph(f"보증 기간과 조건은 상품을 받은 날 시행 중인 {COMPANY} 보증 정책을 따릅니다. "
                  f"문의: 고객센터 {CS_PHONE}, 상담 게시판", BODY),
    ]
    return s


def fetch_tents():
    load_dotenv()
    dsn = (f"host={os.environ['PG_HOST']} port={os.environ['PG_PORT']} user={os.environ['PG_USER']} "
           f"password={os.environ['PG_PASSWORD']} dbname={os.environ['PG_DB']}")
    with psycopg.connect(dsn) as conn:
        return conn.execute("""
            SELECT p.id, p.brand, p.name FROM products p
            JOIN categories c ON c.id = p.category_id
            WHERE c.name = '텐트' ORDER BY p.id
        """).fetchall()


def build(path, story, header, footer):
    doc = SimpleDocTemplate(str(path), pagesize=A4, topMargin=50, bottomMargin=45, leftMargin=50, rightMargin=50)
    draw = header_footer(header, footer)
    doc.build(story, onFirstPage=draw, onLaterPages=draw)


def main():
    OUT_DIR.mkdir(exist_ok=True)
    answers = {"policies": {}, "manuals": []}

    for year, v in VERSIONS.items():
        build(OUT_DIR / f"warranty_policy_{year}.pdf", policy_story(year, v),
              f"{COMPANY} 보증 정책 {year}년판", v["doc_no"])
        answers["policies"][year] = {**v, "effective": v["effective"].isoformat(), "rules": policy_answers(v)}

    for product_id, brand, name in fetch_tents():
        spec = tent_spec(product_id, brand, name)
        build(OUT_DIR / f"manual_{spec['model_no']}.pdf", manual_story(brand, spec),
              f"{brand} | {name} 사용설명서", spec["model_no"])
        answers["manuals"].append(spec)

    (Path(__file__).parent / "answers.json").write_text(json.dumps(answers, ensure_ascii=False, indent=2))
    print(len(list(OUT_DIR.glob("*.pdf"))), "개 PDF")


if __name__ == "__main__":
    main()
