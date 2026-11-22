"""고객, 주문, 상품에 실무에서 있을 열을 덧붙여 init/03_enrich.sql 로 쓴다

처음 만든 데이터(02_seed.sql)에는 CS 가 본인 확인에 쓰는 연락처, 배송 완료일, 상품 코드가 없었다.
기존 값은 하나도 바꾸지 않고 열만 더한다. 시드를 generate.py 와 따로 써서 실습 1~3 결과가 그대로 남는다.
  customers: member_id, phone, email, address
  orders:    delivered_at, tracking_no (취소된 주문은 비움)
  products:  sku, model_no (텐트 모델 번호는 실습 3 사용설명서와 같다)
"""
import os
import random
from datetime import timedelta
from pathlib import Path

import psycopg
from dotenv import load_dotenv

rng = random.Random(4204)

CITIES = {
    "서울": ("서울특별시", ["강남구", "마포구", "송파구", "노원구", "관악구", "성동구"]),
    "경기": ("경기도", ["성남시 분당구", "수원시 영통구", "고양시 일산동구", "용인시 수지구", "부천시"]),
    "인천": ("인천광역시", ["연수구", "남동구", "부평구"]),
    "부산": ("부산광역시", ["해운대구", "수영구", "부산진구"]),
    "대구": ("대구광역시", ["수성구", "달서구"]),
    "대전": ("대전광역시", ["유성구", "서구"]),
    "광주": ("광주광역시", ["북구", "서구", "광산구"]),
}
ROADS = ["중앙로", "대학로", "시청로", "문화로", "공원로", "번영로", "희망로", "새싹길", "은행나무길"]
EMAIL_DOMAINS = ["naver.com", "gmail.com", "daum.net", "kakao.com"]
# 텐트 세 브랜드는 실습 3 사용설명서의 모델 번호(CM-T002 등)와 맞춘다
BRAND_CODES = {
    "콜맨": "CM", "코베아": "KV", "스노우피크": "SP", "베어본즈": "BB", "노르디스크": "ND", "헬리녹스": "HX",
    "테팔": "TF", "해피콜": "HC", "휘슬러": "FS", "실리트": "SL", "테라로사": "TR", "커피리브레": "CL",
    "프릳츠": "FR", "네스프레소": "NS", "일리": "IL", "돌체구스토": "DG", "하리오": "HR", "칼리타": "KT",
    "멜리타": "ML", "만두카": "MD", "나이키": "NK", "룰루레몬": "LL", "반석": "BS", "아이언맥스": "IM",
}
CATEGORY_CODES = {"텐트": "T", "랜턴": "L", "침낭": "S", "캠핑의자": "C", "프라이팬": "F", "냄비": "P",
                  "원두": "B", "캡슐": "K", "드리퍼": "D", "요가매트": "Y", "덤벨": "W"}


def sql_str(value):
    return "NULL" if value is None else "'" + str(value).replace("'", "''") + "'"


def unique(make, used):
    while (value := make()) in used:
        pass
    used.add(value)
    return value


def customer_rows(customers):
    ids, phones = set(), set()
    rows = []
    for customer_id, city in customers:
        member_id = unique(lambda: "".join(rng.choices("abcdefghijklmnopqrstuvwxyz", k=rng.randint(4, 7)))
                           + str(rng.randint(10, 9999)), ids)
        phone = unique(lambda: f"010-{rng.randint(1000, 9999)}-{rng.randint(1000, 9999)}", phones)
        full, districts = CITIES[city]
        address = f"{full} {rng.choice(districts)} {rng.choice(ROADS)} {rng.randint(1, 300)}"
        if rng.random() < 0.6:
            address += f", {rng.randint(101, 115)}동 {rng.randint(1, 25)}{rng.randint(1, 4):02d}호"
        rows.append((customer_id, member_id, phone, f"{member_id}@{rng.choice(EMAIL_DOMAINS)}", address))
    return rows


def order_rows(orders):
    used, rows = set(), []
    for order_id, ordered_at, status in orders:
        if status == "cancelled":  # 보내지 않은 주문이라 배송 기록이 없다
            continue
        delivered = (ordered_at + timedelta(days=rng.randint(1, 4))).replace(
            hour=rng.randint(9, 20), minute=rng.randint(0, 59), second=0)
        rows.append((order_id, f"{delivered:%Y-%m-%d %H:%M:%S}", unique(lambda: str(rng.randint(10**11, 10**12 - 1)), used)))
    return rows


def product_rows(products):
    return [(product_id, f"CNC-{product_id:05d}", f"{BRAND_CODES[brand]}-{CATEGORY_CODES[sub]}{product_id:03d}")
            for product_id, brand, sub in products]


def update_sql(table, columns, casts, rows):
    values = ",\n".join("(" + ", ".join(str(v) if isinstance(v, int) else sql_str(v) for v in row) + ")" for row in rows)
    sets = ", ".join(f"{c} = v.{c}{casts.get(c, '')}" for c in columns[1:])
    return f"UPDATE {table} t SET {sets}\nFROM (VALUES\n{values}\n) AS v({', '.join(columns)})\nWHERE t.id = v.id;\n"


def main():
    load_dotenv()
    dsn = (f"host={os.environ['PG_HOST']} port={os.environ['PG_PORT']} user={os.environ['PG_USER']} "
           f"password={os.environ['PG_PASSWORD']} dbname={os.environ['PG_DB']}")
    with psycopg.connect(dsn) as conn:
        customers = conn.execute("SELECT id, city FROM customers ORDER BY id").fetchall()
        orders = conn.execute("SELECT id, ordered_at, status FROM orders ORDER BY id").fetchall()
        products = conn.execute("""
            SELECT p.id, p.brand, c.name FROM products p JOIN categories c ON c.id = p.category_id ORDER BY p.id
        """).fetchall()

    sql = "\n".join([
        "-- enrich.py 가 만든 파일. 직접 고치지 말고 enrich.py 를 다시 돌린다",
        "-- 여러 번 실행해도 같은 결과가 되게 IF NOT EXISTS 와 UPDATE 만 쓴다\n",
        "ALTER TABLE customers ADD COLUMN IF NOT EXISTS member_id TEXT, ADD COLUMN IF NOT EXISTS phone TEXT,",
        "    ADD COLUMN IF NOT EXISTS email TEXT, ADD COLUMN IF NOT EXISTS address TEXT;",
        "ALTER TABLE orders ADD COLUMN IF NOT EXISTS delivered_at TIMESTAMP, ADD COLUMN IF NOT EXISTS tracking_no TEXT;",
        "ALTER TABLE products ADD COLUMN IF NOT EXISTS sku TEXT, ADD COLUMN IF NOT EXISTS model_no TEXT;\n",
        update_sql("customers", ["id", "member_id", "phone", "email", "address"], {}, customer_rows(customers)),
        update_sql("orders", ["id", "delivered_at", "tracking_no"], {"delivered_at": "::timestamp"}, order_rows(orders)),
        update_sql("products", ["id", "sku", "model_no"], {}, product_rows(products)),
        "CREATE UNIQUE INDEX IF NOT EXISTS customers_member_id ON customers (member_id);",
        "CREATE UNIQUE INDEX IF NOT EXISTS customers_phone ON customers (phone);",
        "CREATE UNIQUE INDEX IF NOT EXISTS products_model_no ON products (model_no);",
        "",
    ])
    out = Path(__file__).parent / "init" / "03_enrich.sql"
    out.write_text(sql, encoding="utf-8")
    print(f"customers {len(customers)}, orders {len(orders)}, products {len(products)} -> {out}")


if __name__ == "__main__":
    main()
