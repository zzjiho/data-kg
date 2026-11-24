"""정리한 결제 로그로 결제, 환불, 실패한 시도를 만들고 기존 그래프(주문, AS)에 잇는다

결제와 실패한 시도는 주문 번호로, 환불은 결제 키로 잇는다. 환불을 AS 에 잇는 건 확실한 단서부터 쓴다.
  1. 환불 사유에 AS 번호가 적혀 있으면 그걸로
  2. 없으면 같은 주문 + 금액이 그 AS 상품 값(단가 × 수량)과 같음 + AS 처리일과 같은 날
  3. 그래도 하나로 안 좁혀지면 잇지 않고 보고한다

uv run python -m log_kg.link
"""
from collections import defaultdict
from datetime import timedelta, timezone

import pandas as pd

from kg_common.runtime import connect
from log_kg.clean import clean

KST_OFFSET = timezone(timedelta(hours=9))


def value(v):
    """pandas 값을 드라이버가 받는 파이썬 값으로. 빈칸은 None"""
    if isinstance(v, pd.Timestamp):
        # neo4j 드라이버 6.4(Python 3.14)는 Asia/Seoul 같은 지역 시간대를 받으면 프로세스가 죽어서 고정 +09:00 으로 넘긴다
        return None if pd.isna(v) else v.to_pydatetime().astimezone(KST_OFFSET)
    if v is None or (not isinstance(v, (list, dict, str)) and pd.isna(v)):
        return None
    return v.item() if hasattr(v, "item") else v


def build_payments(events, webhooks):
    """승인된 결제 하나가 노드 하나. 최종 상태는 일어난 시각 순으로 마지막 웹훅을 따른다"""
    approved = events[events["type"] == "payment.approved"].set_index("payment_key")
    attempts = events[events["type"] == "payment.requested"].groupby("order_id")["at"].agg(["min", "count"])
    # 정리 단계에서 일어난 시각 순으로 정렬해 두어서, 결제마다 마지막 줄이 최종 상태다
    last_hook = webhooks.drop_duplicates("payment_key", keep="last").set_index("payment_key")
    paid_back = events[events["type"] == "payment.canceled"].groupby("payment_key")["cancel_amount"].sum()

    rows = []
    for key in sorted(set(approved.index) | set(last_hook.index)):
        server = approved.loc[key] if key in approved.index else None
        hook = last_hook.loc[key] if key in last_hook.index else None
        order_id = int(server["order_id"] if server is not None else hook["order_id"])
        amount = int(server["amount"] if server is not None else hook["total"])
        if hook is not None:
            status, balance = hook["status"], int(hook["balance"])
        else:
            # 승인 웹훅이 끝내 안 온 결제는 서버 로그의 취소 합계로 상태를 정한다
            balance = amount - int(paid_back.get(key, 0))
            status = "DONE" if balance == amount else ("CANCELED" if balance == 0 else "PARTIAL_CANCELED")
        rows.append({"payment_key": key, "order_id": order_id, "props": {
            "method": value(server["method"] if server is not None else hook["method"]),
            "amount": amount, "balance": balance, "status": status,
            "first_requested_at": value(attempts.loc[order_id, "min"]) if order_id in attempts.index else None,
            "attempts": int(attempts.loc[order_id, "count"]) if order_id in attempts.index else None,
            "approved_at": value(server["pg_approved_at"] if server is not None else hook["approved_at"]),
            "event_id": value(server["event_id"]) if server is not None else None,
            "in_server_log": server is not None, "in_webhook": hook is not None,
        }})
    return rows


def build_cancels(events, webhooks):
    """취소 거래 하나가 노드 하나. 서버 로그와 웹훅 중 한쪽에만 있어도 만든다"""
    server = events[events["type"] == "payment.canceled"].set_index("transaction_key")
    asked = events[events["type"] == "payment.cancel_requested"]
    hooks = webhooks[webhooks["status"] != "DONE"].set_index("transaction_key")

    rows = []
    for tx in sorted(set(server.index) | set(hooks.index)):
        s = server.loc[tx] if tx in server.index else None
        h = hooks.loc[tx] if tx in hooks.index else None
        request = None
        if s is not None:
            # 취소 요청 줄에만 사유와 요청한 사람이 있어서, 같은 결제, 같은 금액의 바로 앞 요청을 찾는다
            same = asked[(asked["payment_key"] == s["payment_key"]) & (asked["cancel_amount"] == s["cancel_amount"])
                         & (asked["at"] <= s["at"])]
            request = same.iloc[-1] if len(same) else None
        rows.append({"transaction_key": tx, "payment_key": s["payment_key"] if s is not None else h["payment_key"], "props": {
            "amount": int(s["cancel_amount"] if s is not None else h["cancel_amount"]),
            "canceled_at": value(s["pg_canceled_at"] if s is not None else h["canceled_at"]),
            "reason": value(request["reason"] if request is not None else h["cancel_reason"]),
            "requested_by": value(request["requested_by"]) if request is not None else None,
            "via_server": s is not None, "in_webhook": h is not None,
            "event_id": value(s["event_id"]) if s is not None else None,
        }})
    return rows


def build_failures(events):
    failed = events[events["type"] == "payment.failed"]
    return [{"event_id": r["event_id"], "order_id": int(r["order_id"]), "props": {
        "attempt": int(r["attempt"]), "method": r["method"], "error_code": r["error_code"],
        "http_status": int(r["http_status"]), "at": value(r["at"])}} for _, r in failed.iterrows()]


def read_as_refunds(driver):
    """AS 엑셀에서 '환불' 로 처리한 건과, 그 상품의 값(단가 × 수량). 주문이 후보로만 이어진 건은 후보마다 한 줄"""
    return [r.data() for r in driver.execute_query("""
        MATCH (a:ASRecord {decision: '환불'})-[:ABOUT]->(p:Product)
        MATCH (a)-[:FOR_ORDER|MAYBE_FOR_ORDER]->(o:Order)-[c:CONTAINS]->(p)
        RETURN a.as_no AS as_no, a.handled AS handled, o.id AS order_id, c.price * c.quantity AS amount
        ORDER BY as_no
    """).records]


def read_cancels(driver):
    """그래프에 들어간 환불과 그 주문. AS 와 짝지을 때 쓴다"""
    return [{"transaction_key": r["tx"], "order_id": r["order_id"], "amount": r["amount"], "reason": r["reason"],
             "canceled_at": r["at"].to_native()} for r in driver.execute_query("""
        MATCH (o:Order)-[:PAID_BY]->(:Payment)-[:CANCELED_BY]->(c:Cancel)
        RETURN c.transaction_key AS tx, o.id AS order_id, c.amount AS amount, c.reason AS reason, c.canceled_at AS at
        ORDER BY tx
    """).records]


def match_refunds(as_rows, cancels):
    by_order = defaultdict(list)
    for c in cancels:
        by_order[c["order_id"]].append(c)
    candidates = defaultdict(list)
    for r in as_rows:
        candidates[r["as_no"]].append(r)

    links, problems, used = [], [], set()
    for as_no, rows in candidates.items():
        named = [c for c in cancels if c["reason"] and as_no in c["reason"]]
        if len(named) == 1:
            links.append({"from": as_no, "to": named[0]["transaction_key"], "by": "사유의 AS 번호"})
            used.add(named[0]["transaction_key"])
            continue
        hits = [c for r in rows for c in by_order[r["order_id"]]
                if c["transaction_key"] not in used and c["amount"] == r["amount"]
                and c["canceled_at"].date() == r["handled"].to_native()]
        if len(hits) == 1:
            links.append({"from": as_no, "to": hits[0]["transaction_key"], "by": "주문, 금액, 날짜"})
            used.add(hits[0]["transaction_key"])
        else:
            problems.append({"as_no": as_no, "reason": "결제 로그에 맞는 환불이 없음" if not hits else f"후보 {len(hits)}개"})
    return links, problems


def link_logs(logs=None):
    """로그만으로 만들 수 있는 것: 결제, 환불, 실패한 시도"""
    cleaned = clean(logs) if logs else clean()
    events, webhooks = cleaned["events"], cleaned["webhooks"]
    return {"payments": build_payments(events, webhooks), "cancels": build_cancels(events, webhooks),
            "failures": build_failures(events), "cleaned": cleaned}


def link_refunds(driver):
    """그래프에 있는 AS 환불과 결제 환불을 짝짓는다. AS 는 실습 4 에서 다시 넣으면 새로 생겨서 매번 그래프에서 읽는다"""
    return match_refunds(read_as_refunds(driver), read_cancels(driver))


if __name__ == "__main__":
    result = link_logs()
    print(f"결제 {len(result['payments'])}, 환불 {len(result['cancels'])}, 실패한 시도 {len(result['failures'])}")
    with connect() as driver:
        links, problems = link_refunds(driver)
    for l in links:
        print(f"  AS {l['from']} → 환불 {l['to'][:8]}…  ({l['by']})")
    for p in problems:
        print(f"  못 이음 {p['as_no']}  {p['reason']}")
