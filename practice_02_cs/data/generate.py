"""상담 글 더미 데이터를 만들어 tickets.sql로 쓴다.

실습 1의 Postgres에서 고객이 실제로 산 상품을 읽어, 그 상품에 대한 상담 글을 만든다.
시드가 고정이라 몇 번을 돌려도 같은 데이터가 나온다.
그래프로 뽑은 답이 맞는지 채점할 수 있게 규칙을 일부러 넣는다.
  1. 콜맨 텐트 상담은 10번 중 6번이 방수 불량이다
  2. 같은 불만도 글마다 다르게 쓴다 ("물이 새요", "바닥이 젖었어요")
  3. 상품도 글마다 다르게 부른다 (전체 이름, "콜맨 텐트", "텐트", "지난번에 산 거")
정답은 ticket_labels 테이블에 따로 둔다. LLM에게는 보여 주지 않는다.
"""

import os
import random
import sys
from datetime import timedelta
from pathlib import Path

import psycopg
from dotenv import load_dotenv

random.seed(7)

N_TICKETS = 150

# 불만 -> 쓸 수 있는 소분류, 글에 쓰는 표현들
ISSUES = {
    "방수 불량": (["텐트"], [
        "비 오니까 바닥이 다 젖었어요",
        "물이 새요",
        "방수가 너무 약해요",
        "이음새로 빗물이 들어와요",
    ]),
    "지퍼 고장": (["텐트", "침낭"], [
        "지퍼가 안 올라가요",
        "지퍼가 뜯어졌어요",
        "지퍼 손잡이가 빠졌어요",
    ]),
    "코팅 벗겨짐": (["프라이팬", "냄비"], [
        "코팅이 벗겨져요",
        "한 달 만에 코팅이 일어났어요",
        "바닥이 자꾸 눌어붙어요",
    ]),
    "배송 지연": (None, [
        "주문한 지 일주일이 지났는데 아직 안 왔어요",
        "배송이 너무 늦어요",
        "언제 도착하는지 알려 주세요",
    ]),
    "구성품 누락": (None, [
        "구성품이 하나 빠져 있어요",
        "설명서에 있는 부품이 안 들어 있어요",
        "부속이 모자라요",
    ]),
    "파손": (None, [
        "받자마자 깨져 있었어요",
        "박스를 열어 보니 찌그러져 있어요",
        "손잡이가 부러져서 왔어요",
    ]),
}

OPENERS = ["안녕하세요.", "문의드려요.", "", "급해요."]
CLOSERS = ["환불 가능한가요?", "교환 부탁드려요.", "어떻게 해야 하나요?", "확인 부탁드립니다.", ""]


def connect():
    load_dotenv()
    dsn = (
        f"host={os.environ['PG_HOST']} port={os.environ['PG_PORT']} "
        f"user={os.environ['PG_USER']} password={os.environ['PG_PASSWORD']} "
        f"dbname={os.environ['PG_DB']}"
    )
    return psycopg.connect(dsn)


def fetch_purchases(conn):
    """고객이 산 상품을 (고객, 상품, 브랜드, 소분류, 상품 이름, 주문 시각)으로 읽는다"""
    return conn.execute("""
        SELECT o.customer_id, p.id, p.brand, c.name, p.name, o.ordered_at
        FROM orders o
        JOIN order_items oi ON oi.order_id = o.id
        JOIN products p     ON p.id = oi.product_id
        JOIN categories c   ON c.id = p.category_id
        ORDER BY o.id, p.id
    """).fetchall()


def pick_issue(brand, sub):
    # 규칙 1: 콜맨 텐트는 60%가 방수 불량
    if sub == "텐트" and brand == "콜맨" and random.random() < 0.6:
        return "방수 불량"
    usable = [name for name, (subs, _) in ISSUES.items() if subs is None or sub in subs]
    return random.choice(usable)


def mention(brand, sub, full_name):
    # 규칙 3: 상품을 부르는 방법을 섞는다
    r = random.random()
    if r < 0.35:
        return full_name
    if r < 0.70:
        return f"{brand} {sub}"
    if r < 0.90:
        return sub
    return "지난번에 산 거"


def sql_str(s):
    return "'" + s.replace("'", "''") + "'"


def main():
    with connect() as conn:
        purchases = fetch_purchases(conn)

    # 텐트 상담이 너무 적지 않게 텐트 구매를 더 자주 뽑는다
    weights = [8 if sub == "텐트" else 1 for _, _, _, sub, _, _ in purchases]
    picked = random.choices(purchases, weights=weights, k=N_TICKETS)

    tickets, labels = [], []
    for i, (customer_id, product_id, brand, sub, full_name, ordered_at) in enumerate(picked, start=1):
        issue = pick_issue(brand, sub)
        phrase = random.choice(ISSUES[issue][1])  # 규칙 2
        parts = [random.choice(OPENERS), f"{mention(brand, sub, full_name)} {phrase}.", random.choice(CLOSERS)]
        text = " ".join(p for p in parts if p)
        created_at = ordered_at + timedelta(days=random.randint(1, 30), hours=random.randint(0, 23))
        tickets.append(f"({i}, {customer_id}, '{created_at:%Y-%m-%d %H:%M:%S}', {sql_str(text)})")
        labels.append(f"({i}, {product_id}, {sql_str(issue)})")

    sql = "\n".join([
        "-- generate.py가 만든 파일. 직접 고치지 않는다",
        "DROP TABLE IF EXISTS ticket_labels;",
        "DROP TABLE IF EXISTS tickets;",
        "CREATE TABLE tickets (",
        "    id          int PRIMARY KEY,",
        "    customer_id int NOT NULL REFERENCES customers(id),",
        "    created_at  timestamp NOT NULL,",
        "    text        text NOT NULL",
        ");",
        "-- 채점용 정답. 상담 시스템에는 원래 없는 값이라 LLM에게 보여 주지 않는다",
        "CREATE TABLE ticket_labels (",
        "    ticket_id  int PRIMARY KEY REFERENCES tickets(id),",
        "    product_id int NOT NULL REFERENCES products(id),",
        "    issue      text NOT NULL",
        ");",
        "INSERT INTO tickets VALUES\n" + ",\n".join(tickets) + ";",
        "INSERT INTO ticket_labels VALUES\n" + ",\n".join(labels) + ";",
        "",
    ])
    out = Path(__file__).parent / "tickets.sql"
    out.write_text(sql, encoding="utf-8")
    print(out, len(tickets), "건", file=sys.stderr)


if __name__ == "__main__":
    main()
