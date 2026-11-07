"""쇼핑몰 더미 데이터를 만들어 init/02_seed.sql로 쓴다. 표준 라이브러리만 쓴다.

시드가 고정이라 몇 번을 돌려도 같은 데이터가 나온다.
그래프로 찾았을 때 답이 맞는지 확인할 수 있게 패턴 3개를 일부러 심는다.
  1. 텐트를 산 주문의 60%에는 랜턴도 들어 있다
  2. 20대는 커피 캡슐을 다른 나이대보다 훨씬 자주 산다
  3. 원두를 산 주문의 50%에는 드리퍼도 들어 있다
"""

import random
from datetime import date, datetime, timedelta
from pathlib import Path

random.seed(42)

N_CUSTOMERS = 200
N_ORDERS = 1000

# 대분류 -> 소분류 -> 브랜드 목록
CATALOG = {
    "캠핑": {
        "텐트": ["코베아", "스노우피크", "콜맨"],
        "랜턴": ["코베아", "베어본즈", "콜맨"],
        "침낭": ["스노우피크", "콜맨", "노르디스크"],
        "캠핑의자": ["헬리녹스", "콜맨", "코베아"],
    },
    "주방": {
        "프라이팬": ["테팔", "해피콜", "휘슬러"],
        "냄비": ["휘슬러", "실리트", "해피콜"],
    },
    "커피": {
        "원두": ["테라로사", "커피리브레", "프릳츠"],
        "캡슐": ["네스프레소", "일리", "돌체구스토"],
        "드리퍼": ["하리오", "칼리타", "멜리타"],
    },
    "운동": {
        "요가매트": ["만두카", "나이키", "룰루레몬"],
        "덤벨": ["반석", "나이키", "아이언맥스"],
    },
}

# 소분류별 가격대 (원)
PRICE_RANGE = {
    "텐트": (150_000, 900_000),
    "랜턴": (30_000, 150_000),
    "침낭": (80_000, 400_000),
    "캠핑의자": (40_000, 200_000),
    "프라이팬": (20_000, 120_000),
    "냄비": (40_000, 300_000),
    "원두": (12_000, 35_000),
    "캡슐": (8_000, 25_000),
    "드리퍼": (10_000, 40_000),
    "요가매트": (25_000, 150_000),
    "덤벨": (15_000, 90_000),
}

MODEL_WORDS = ["라이트", "프로", "클래식", "에어", "맥스", "미니", "플러스", "오리진", "스탠다드"]

SURNAMES = ["김", "이", "박", "최", "정", "강", "조", "윤", "장", "임", "한", "오", "서", "신", "권"]
GIVEN = ["민준", "서연", "도윤", "지우", "하준", "서윤", "시우", "하은", "지호", "수아",
         "예준", "지민", "주원", "채원", "현우", "다은", "건우", "소율", "우진", "윤서"]  # fmt: skip
CITIES = ["서울", "서울", "서울", "경기", "경기", "인천", "부산", "대구", "대전", "광주"]
AGE_GROUPS = ["20대", "30대", "40대", "50대"]


def sql_str(value: str) -> str:
    """SQL 문자열 리터럴로 바꾼다."""
    return "'" + value.replace("'", "''") + "'"


def make_categories() -> tuple[list[tuple], dict[str, int]]:
    """대분류 4개와 소분류 11개. 소분류 이름 -> id 사전도 돌려준다."""
    rows = []
    sub_ids = {}
    next_id = 1
    for top, subs in CATALOG.items():
        top_id = next_id
        rows.append((top_id, top, None))
        next_id += 1
        for sub in subs:
            rows.append((next_id, sub, top_id))
            sub_ids[sub] = next_id
            next_id += 1
    return rows, sub_ids


def make_products(sub_ids: dict[str, int]) -> tuple[list[tuple], dict[str, list[int]]]:
    """상품 100개. 소분류마다 9~10개. 소분류 이름 -> 상품 id 목록도 돌려준다."""
    subs = [sub for top in CATALOG.values() for sub in top]
    counts = [9] * len(subs)
    for i in range(100 - sum(counts)):
        counts[i] += 1

    rows = []
    by_sub: dict[str, list[int]] = {}
    product_id = 1
    for sub, count in zip(subs, counts):
        brands = next(top[sub] for top in CATALOG.values() if sub in top)
        low, high = PRICE_RANGE[sub]
        used = set()
        for _ in range(count):
            brand = random.choice(brands)
            word = random.choice(MODEL_WORDS)
            while (brand, word) in used:
                brand, word = random.choice(brands), random.choice(MODEL_WORDS)
            used.add((brand, word))
            price = random.randrange(low, high, 1000)
            rows.append((product_id, f"{brand} {word} {sub}", sub_ids[sub], brand, price))
            by_sub.setdefault(sub, []).append(product_id)
            product_id += 1
    return rows, by_sub


def make_customers() -> list[tuple]:
    """고객 200명. 가입일은 2025년 한 해."""
    rows = []
    for customer_id in range(1, N_CUSTOMERS + 1):
        name = random.choice(SURNAMES) + random.choice(GIVEN)
        gender = random.choice(["M", "F"])
        age = random.choice(AGE_GROUPS)
        city = random.choice(CITIES)
        joined = date(2025, 1, 1) + timedelta(days=random.randrange(365))
        rows.append((customer_id, name, gender, age, city, joined))
    return rows


def make_orders(
    customers: list[tuple],
    by_sub: dict[str, list[int]],
    price: dict[int, int],
) -> tuple[list[tuple], list[tuple]]:
    """주문 1000건과 주문 상품. 고객마다 좋아하는 대분류가 1~2개 있다. 단가는 상품 가격 그대로."""
    favorites = {c[0]: random.sample(list(CATALOG), random.choice([1, 2])) for c in customers}
    age_of = {c[0]: c[3] for c in customers}
    joined_of = {c[0]: c[5] for c in customers}

    orders = []
    items = []
    for order_id in range(1, N_ORDERS + 1):
        customer_id = random.randint(1, N_CUSTOMERS)

        # 주문 시각 - 가입일부터 2026-10-31 사이
        start = datetime.combine(joined_of[customer_id], datetime.min.time())
        span = (datetime(2026, 10, 31) - start).total_seconds()
        ordered_at = start + timedelta(seconds=random.randrange(int(span)))
        status = random.choices(["delivered", "cancelled", "refunded"], [90, 6, 4])[0]
        orders.append((order_id, customer_id, ordered_at.replace(microsecond=0), status))

        # 기본 상품 - 70%는 좋아하는 대분류에서, 30%는 아무 데서나
        picked: set[int] = set()
        for _ in range(random.choice([1, 1, 2, 2, 2, 3])):
            if random.random() < 0.7:
                top = random.choice(favorites[customer_id])
            else:
                top = random.choice(list(CATALOG))
            sub = random.choice(list(CATALOG[top]))
            picked.add(random.choice(by_sub[sub]))

        # 패턴 2 - 20대는 40% 확률로 캡슐을 하나 더 산다
        if age_of[customer_id] == "20대" and random.random() < 0.4:
            picked.add(random.choice(by_sub["캡슐"]))

        # 패턴 1 - 텐트가 있으면 60% 확률로 랜턴을 붙인다
        has = {sub: any(p in by_sub[sub] for p in picked) for sub in ("텐트", "원두")}
        if has["텐트"] and random.random() < 0.6:
            picked.add(random.choice(by_sub["랜턴"]))

        # 패턴 3 - 원두가 있으면 50% 확률로 드리퍼를 붙인다
        if has["원두"] and random.random() < 0.5:
            picked.add(random.choice(by_sub["드리퍼"]))

        for product_id in sorted(picked):
            items.append((order_id, product_id, random.choice([1, 1, 1, 2]), price[product_id]))
    return orders, items


def values_sql(table: str, columns: str, rows: list[tuple]) -> str:
    """INSERT 문 하나. 값은 문자열, 숫자, NULL, 날짜만 나온다."""

    def literal(value: object) -> str:
        if value is None:
            return "NULL"
        if isinstance(value, int):
            return str(value)
        return sql_str(str(value))

    lines = ",\n".join("(" + ", ".join(literal(v) for v in row) + ")" for row in rows)
    return f"INSERT INTO {table} ({columns}) VALUES\n{lines};\n"


def main() -> None:
    categories, sub_ids = make_categories()
    products, by_sub = make_products(sub_ids)
    customers = make_customers()
    price = {p[0]: p[4] for p in products}
    orders, items = make_orders(customers, by_sub, price)

    seed = "\n".join([
        "-- generate.py가 만든 파일. 직접 고치지 말고 generate.py를 다시 돌린다\n",
        values_sql("categories", "id, name, parent_id", categories),
        values_sql("products", "id, name, category_id, brand, price", products),
        values_sql("customers", "id, name, gender, age_group, city, joined_at", customers),
        values_sql("orders", "id, customer_id, ordered_at, status", orders),
        values_sql("order_items", "order_id, product_id, quantity, price", items),
    ])  # fmt: skip
    out = Path(__file__).parent / "init" / "02_seed.sql"
    out.write_text(seed, encoding="utf-8")
    print(
        f"categories {len(categories)}, products {len(products)}, customers {len(customers)}, "
        f"orders {len(orders)}, order_items {len(items)} -> {out}"
    )


if __name__ == "__main__":
    main()
