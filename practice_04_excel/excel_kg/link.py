"""정리한 AS 표의 행마다 그래프의 어느 고객, 상품, 주문인지 찾는다

확실한 단서부터 쓴다. 고객은 상담 번호, 주문 번호, 연락처 → 이름과 연락처 뒷자리, 지역 → 산 상품 순서로,
상품은 그 주문에 든 상품, 없으면 그 고객이 산 상품 중에서만 비슷한 이름을 고른다.
끝까지 못 가리면 억지로 고르지 않고 problems 에 남긴다.

uv run python -m excel_kg.link
"""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher

import pandas as pd

from excel_kg.clean import clean
from kg_common.runtime import connect

MIN_SIMILARITY = 0.6
# 1등과 2등 점수 차가 이보다 작으면 어느 쪽인지 모른다고 본다
MIN_GAP = 0.05


@dataclass
class Graph:
    """링킹에 필요한 기존 노드를 한 번에 읽어 둔 것"""
    customers: dict = field(default_factory=dict)      # id → (이름, 지역, 전화번호)
    by_name: dict = field(default_factory=lambda: defaultdict(list))
    by_phone: dict = field(default_factory=dict)
    ticket_owner: dict = field(default_factory=dict)   # 상담 id → 고객 id
    products: dict = field(default_factory=dict)       # id → 이름
    orders: dict = field(default_factory=dict)         # id → {customer, delivered_at, status, items}
    bought: dict = field(default_factory=lambda: defaultdict(list))  # 고객 id → [(주문 id, 배송 완료 시각, 상품 id)]


def read_graph(driver):
    g = Graph()
    for r in driver.execute_query(
            "MATCH (c:Customer) RETURN c.id AS id, c.name AS name, c.city AS city, c.phone AS phone").records:
        g.customers[r["id"]] = (r["name"], r["city"], r["phone"])
        g.by_name[r["name"]].append(r["id"])
        g.by_phone[r["phone"]] = r["id"]
    for r in driver.execute_query("MATCH (c:Customer)-[:WROTE]->(t:Ticket) RETURN t.id AS t, c.id AS c").records:
        g.ticket_owner[r["t"]] = r["c"]
    for r in driver.execute_query("MATCH (p:Product) RETURN p.id AS id, p.name AS name").records:
        g.products[r["id"]] = r["name"]
    for r in driver.execute_query("""
        MATCH (c:Customer)-[:ORDERED]->(o:Order)-[:CONTAINS]->(p:Product)
        RETURN o.id AS o, c.id AS c, o.delivered_at AS at, o.status AS status, collect(p.id) AS items
    """).records:
        at = r["at"] and r["at"].to_native()  # 취소된 주문은 배송 완료일이 없다
        g.orders[r["o"]] = {"customer": r["c"], "delivered_at": at, "status": r["status"], "items": r["items"]}
        if r["status"] == "delivered":  # 취소된 주문의 상품은 AS 를 받을 수 없다
            g.bought[r["c"]] += [(r["o"], at, p) for p in r["items"]]
    return g


def similarity(a, b):
    # 상담원마다 띄어쓰기가 달라서 공백을 빼고 비교한다
    return SequenceMatcher(None, a.replace(" ", ""), b.replace(" ", "")).ratio()


def best(scores):
    """{후보: 점수} 에서 확실한 1등. 점수가 낮거나 2등과 비슷하면 None"""
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    if not ranked or ranked[0][1] < MIN_SIMILARITY:
        return None
    if len(ranked) > 1 and ranked[0][1] - ranked[1][1] < MIN_GAP:
        return None
    return ranked[0][0]


def product_score(g, text, product_ids):
    return {p: similarity(text, g.products[p]) for p in set(product_ids)}


def link_customer(row, g):
    """(고객 id, 쓴 단서). 못 가리면 ValueError"""
    by_number = {}
    if row["ticket_id"] is not None:
        by_number["상담 번호"] = g.ticket_owner.get(row["ticket_id"])
    if row["order_id"] is not None:
        by_number["주문 번호"] = g.orders.get(row["order_id"], {}).get("customer")
    if row["phone"] is not None:
        by_number["연락처"] = g.by_phone.get(row["phone"])
    if None in by_number.values():
        raise ValueError("그래프에 없는 번호")
    if len(set(by_number.values())) > 1:
        raise ValueError(f"{', '.join(by_number)} 가 가리키는 고객이 서로 다름")
    if by_number:
        customer = next(iter(by_number.values()))
        # 번호가 가리키는 고객과 적힌 이름이 다르면 번호를 잘못 적었을 수 있어서 그냥 믿지 않는다
        if g.customers[customer][0] != row["customer_name"]:
            raise ValueError("번호의 고객과 적힌 이름이 다름")
        return customer, ", ".join(by_number)

    candidates = g.by_name.get(row["customer_name"], [])
    clue = "이름"
    if row["phone_last4"] and len(candidates) > 1:
        candidates = [c for c in candidates if g.customers[c][2].endswith(row["phone_last4"])]
        clue += ", 연락처 뒷자리"
    if row["customer_city"] and len(candidates) > 1:
        candidates = [c for c in candidates if g.customers[c][1] == row["customer_city"]]
        clue += ", 지역"
    if len(candidates) == 1:
        return candidates[0], clue
    if not candidates:
        raise ValueError("그래프에 없는 이름")
    # 같은 이름이 여럿이면 적힌 상품을 실제로 산 사람을 고른다
    scores = {c: max(product_score(g, row["product_text"], [p for _, _, p in g.bought[c]]).values(), default=0)
              for c in candidates}
    if (customer := best(scores)) is None:
        raise ValueError(f"같은 이름 {len(candidates)}명 중 못 가림")
    return customer, f"{clue}, 산 상품"


def link_product(row, customer, g):
    if row["order_id"] is not None:
        pool, clue = g.orders[row["order_id"]]["items"], "주문에 든 상품"
    else:
        pool, clue = [p for _, _, p in g.bought[customer]], "고객이 산 상품"
    if (product := best(product_score(g, row["product_text"], pool))) is None:
        raise ValueError(f"{clue} {len(set(pool))}개 중 못 가림")
    return product, clue


def link_order(row, customer, product, g):
    """(확실한 주문 id 또는 None, 후보 주문 id 목록, 쓴 단서)"""
    if row["order_id"] is not None:
        return row["order_id"], [], "주문 번호"
    candidates = sorted(o for o, at, p in g.bought[customer] if p == product and at.date() <= row["reported"])
    if not candidates:
        raise ValueError("접수일 전에 받은 주문이 없음")
    if len(candidates) == 1:
        return candidates[0], [], "고객이 산 주문"
    # 같은 상품을 여러 번 샀으면 어느 주문인지 모른다. 하나를 찍지 않고 후보를 다 남겨 판정 때 각각 본다
    return None, candidates, f"후보 {len(candidates)}개"


def link(records, g):
    """고객, 상품, 주문 id 와 각각 어떤 단서로 찾았는지 붙인 표, 못 이은 행 목록"""
    rows, problems = [], []
    # pandas 의 빈칸(NA)은 if 로 검사할 수 없어서 None 으로 바꿔 둔다
    for row in records.astype(object).where(records.notna(), None).to_dict("records"):
        out = {**row, "customer_id": None, "product_id": None, "linked_order_id": None, "order_candidates": []}
        try:
            out["customer_id"], out["customer_by"] = link_customer(row, g)
            out["product_id"], out["product_by"] = link_product(row, out["customer_id"], g)
            out["linked_order_id"], out["order_candidates"], out["order_by"] = link_order(
                row, out["customer_id"], out["product_id"], g)
        except ValueError as e:
            problems.append({"as_no": row["as_no"], "reason": str(e), "customer": row["customer_name"],
                             "product": row["product_text"]})
        rows.append(out)
    return pd.DataFrame(rows), problems


if __name__ == "__main__":
    records, _, _ = clean()
    with connect() as driver:
        g = read_graph(driver)
    linked, problems = link(records, g)
    uncertain = sum(1 for c in linked["order_candidates"] if c)
    print(f"AS {len(linked)}건 중 주문까지 확실한 건 {linked['linked_order_id'].notna().sum()}, "
          f"주문 후보가 여럿인 건 {uncertain}, 못 이은 건 {len(problems)}")
    for col in ["customer_by", "product_by", "order_by"]:
        print(col, dict(Counter(linked[col].dropna())))
    for p in problems:
        print(f"  {p['as_no']}  {p['customer']}  {p['product']}  {p['reason']}")
