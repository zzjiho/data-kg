"""결제 이벤트 로그 두 개와 채점용 정답(answers.json)을 만든다

실무처럼 결제 기록이 두 곳에 남는다. 형식과 에러 코드, 재전송 간격은 토스페이먼츠 개발자 문서를 따른다.
  logs/payment_events.jsonl  우리 결제 서버 로그. 시각은 UTC(Z), PG 가 준 시각은 +09:00
  logs/pg_webhooks.jsonl     PG 가 보낸 PAYMENT_STATUS_CHANGED 웹훅을 게이트웨이가 받은 그대로 쌓은 것.
                             body.createdAt 은 시간대 표시 없는 한국 시간
실습 1 주문 상태, 실습 4 AS 처리와 맞춘다.
  배송 완료, 환불 주문은 승인. 그중 일부는 카드 승인 실패 뒤 다시 시도해서 승인
  취소 주문은 결제를 포기했거나(승인 없음) 배송 전에 전액 취소
  환불 주문은 반품으로 전액 취소, AS 에서 '환불' 로 처리한 건은 그 상품만 부분 취소
질문 2번용으로 기록과 실제가 어긋난 건을 심는다.
  AS 엑셀에는 환불인데 결제 취소가 없는 건 2, AS 기록 없이 PG 관리자 화면에서 취소한 건 2
로그 단골 문제도 넣는다: 웹훅 재전송 중복과 늦은 도착, 서버 로그 중복과 순서 뒤바뀜,
웹훅 주소 설정 오류 이틀 동안 끝내 안 온 웹훅, 로그 파일을 바꿀 때 잘린 줄
"""
import copy
import json
import os
import random
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
from dotenv import load_dotenv

rng = random.Random(5)

DATA_DIR = Path(__file__).parent
AS_ANSWERS = DATA_DIR.parents[1] / "practice_04_excel" / "data" / "answers.json"
KST = ZoneInfo("Asia/Seoul")
UTC = timezone.utc

# (코드, HTTP 상태, 서버가 남긴 메시지, 가중치). 코드는 토스페이먼츠 결제 승인 API 의 에러 코드
FAILURES = [
    ("REJECT_CARD_PAYMENT", 403, "한도초과 혹은 잔액부족으로 결제에 실패했습니다.", 40),
    ("FAILED_CARD_COMPANY_RESPONSE", 500, "카드사에서 오류가 발생했습니다.", 15),
    ("REJECT_CARD_COMPANY", 403, "결제 승인이 거절되었습니다.", 12),
    ("EXCEED_MAX_DAILY_PAYMENT_COUNT", 400, "하루 결제 가능 횟수를 초과했습니다.", 10),
    ("INVALID_CARD_EXPIRATION", 400, "카드 정보를 다시 확인해주세요. (유효기간)", 10),
    ("INVALID_STOPPED_CARD", 400, "정지된 카드 입니다.", 8),
    ("INVALID_CARD_NUMBER", 400, "카드번호를 다시 확인해주세요.", 5),
]
METHODS = [("카드", 70), ("간편결제", 25), ("계좌이체", 5)]
RETRY_MINUTES = [1, 4, 16, 64, 256, 1024, 4096]  # 웹훅 재전송 간격
# 웹훅 주소를 잘못 바꿔 둔 이틀. 재전송 7번이 모두 이 안에서 실패해서 이때 보낸 웹훅은 끝내 안 온다
OUTAGE = (datetime(2025, 11, 3, tzinfo=KST), datetime(2025, 11, 5, tzinfo=KST))
N_NOT_EXECUTED = 2
N_CONSOLE = 2
AS_REASONS = ["불량 환불", "AS 환불 처리", "고객 불만 환불"]


def connect():
    load_dotenv()
    dsn = (f"host={os.environ['PG_HOST']} port={os.environ['PG_PORT']} user={os.environ['PG_USER']} "
           f"password={os.environ['PG_PASSWORD']} dbname={os.environ['PG_DB']}")
    return psycopg.connect(dsn)


def fetch():
    with connect() as conn:
        orders = conn.execute("""
            SELECT o.id, c.member_id, o.ordered_at, o.status, o.delivered_at
            FROM orders o JOIN customers c ON c.id = o.customer_id ORDER BY o.id
        """).fetchall()
        items = conn.execute("""
            SELECT oi.order_id, oi.product_id, oi.quantity, oi.price, p.name
            FROM order_items oi JOIN products p ON p.id = oi.product_id ORDER BY oi.order_id, oi.product_id
        """).fetchall()
    return orders, items


def utc_z(dt):
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def kst_offset(dt):
    return dt.astimezone(KST).isoformat(timespec="seconds")


def kst_naive(dt):
    return dt.astimezone(KST).strftime("%Y-%m-%dT%H:%M:%S.%f")


def token(n, chars="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"):
    return "".join(rng.choices(chars, k=n))


def pick(weighted):
    return rng.choices([w[:-1] for w in weighted], [w[-1] for w in weighted])[0]


def business_time(day):
    """그날 업무 시간(10~18시) 중 아무 때"""
    return datetime(day.year, day.month, day.day, rng.randint(10, 17), rng.randint(0, 59), rng.randint(0, 59), tzinfo=KST)


class Log:
    """서버 로그 이벤트와 PG 웹훅을 발생 시각과 함께 모은다"""

    def __init__(self):
        self.events, self.webhooks = [], []

    def event(self, at, type_, order_id, member_id, **fields):
        self.events.append((at, {"event_id": token(24, "0123456789abcdef"), "type": type_, "occurred_at": utc_z(at),
                                 "order_id": order_id, "member_id": member_id, **fields}))

    def webhook(self, at, payment):
        body = {"eventType": "PAYMENT_STATUS_CHANGED", "createdAt": kst_naive(at), "data": copy.deepcopy(payment)}
        self.webhooks.append((at, body))


def plan_cancels(order_id, status, approved, delivered_at, items, as_refunds, console):
    """(시각, 금액, 사유, 누가, AS 번호) 목록"""
    total = sum(q * p for _, q, p, _ in items)
    plans = []
    if status == "cancelled":
        # 결제하자마자 취소하는 고객이 있어서, 승인 웹훅이 재전송되는 사이에 취소 웹훅이 먼저 도착하기도 한다
        delay = timedelta(seconds=rng.randint(30, 150)) if rng.random() < 0.3 else timedelta(minutes=rng.randint(10, 1200))
        plans.append((approved + delay, total, "고객 주문 취소", "customer", None))
    if status == "refunded":
        day = delivered_at.date() + timedelta(days=rng.randint(2, 10))
        plans.append((business_time(day), total, "반품 환불", "customer", None))
    price = {product_id: q * p for product_id, q, p, _ in items}
    for r in as_refunds.get(order_id, []):
        reason = rng.choice(AS_REASONS + [f"{r['as_no']} 환불"])
        plans.append((business_time(datetime.fromisoformat(r["handled"])), price[r["product_id"]], reason, "cs", r["as_no"]))
    if order_id in console:
        day = delivered_at.date() + timedelta(days=rng.randint(5, 60))
        plans.append((business_time(day), price[console[order_id]], "관리자 취소", "admin", None))
    return sorted(plans, key=lambda p: p[0])


def simulate(orders, items, as_refunds, console):
    by_order = defaultdict(list)
    for order_id, product_id, quantity, price, name in items:
        by_order[order_id].append((product_id, quantity, price, name))

    log, truth = Log(), {}
    for order_id, member_id, ordered_at, status, delivered_at in orders:
        its = by_order[order_id]
        total = sum(q * p for _, q, p, _ in its)
        t = ordered_at.replace(tzinfo=KST) + timedelta(seconds=rng.randint(3, 40))
        first = t
        abandon = status == "cancelled" and rng.random() < 0.55
        n_fail = rng.randint(1, 3) if abandon else (rng.choice([1, 1, 2]) if rng.random() < 0.09 else 0)
        # 승인 실패 코드는 카드 결제에서만 나온다
        method = "카드" if n_fail else pick(METHODS)[0]

        failures, attempt = [], 0
        for _ in range(n_fail):
            attempt += 1
            log.event(t, "payment.requested", order_id, member_id, attempt=attempt, method=method, amount=total)
            code, http, message = pick(FAILURES)
            failed = t + timedelta(seconds=rng.uniform(1.5, 6))
            log.event(failed, "payment.failed", order_id, member_id, attempt=attempt, method=method,
                      error_code=code, http_status=http, error_message=message)
            failures.append(code)
            t = failed + timedelta(seconds=rng.randint(20, 1200))
        if abandon:
            truth[order_id] = {"status": "ABORTED", "total": total, "failures": failures, "first_requested_at": kst_offset(first)}
            continue

        attempt += 1
        if n_fail and rng.random() < 0.3:  # 카드가 안 되면 간편결제로 바꿔 내기도 한다
            method = "간편결제"
        log.event(t, "payment.requested", order_id, member_id, attempt=attempt, method=method, amount=total)
        approved = t + timedelta(seconds=rng.uniform(2, 8))
        payment = {
            "version": "2022-11-16", "paymentKey": token(32), "type": "NORMAL", "orderId": f"ORD-{order_id:06d}",
            "orderName": its[0][3] + (f" 외 {len(its) - 1}건" if len(its) > 1 else ""),
            "status": "DONE", "method": method, "totalAmount": total, "balanceAmount": total,
            "requestedAt": kst_offset(first), "approvedAt": kst_offset(approved),
            "lastTransactionKey": token(32, "0123456789abcdef"), "cancels": None, "failure": None,
        }
        log.event(approved, "payment.approved", order_id, member_id, attempt=attempt, method=method, amount=total,
                  payment_key=payment["paymentKey"], pg_approved_at=payment["approvedAt"])
        log.webhook(approved + timedelta(seconds=1), payment)

        cancels = []
        for at, amount, reason, by, as_no in plan_cancels(order_id, status, approved, delivered_at, its, as_refunds, console):
            tx = token(32, "0123456789abcdef")
            payment["balanceAmount"] -= amount
            payment["status"] = "CANCELED" if payment["balanceAmount"] == 0 else "PARTIAL_CANCELED"
            payment["lastTransactionKey"] = tx
            payment["cancels"] = (payment["cancels"] or []) + [
                {"cancelAmount": amount, "cancelReason": reason, "canceledAt": kst_offset(at), "transactionKey": tx,
                 "cancelStatus": "DONE"}]
            # PG 관리자 화면에서 직접 취소하면 우리 서버를 거치지 않아 웹훅으로만 알게 된다
            if by != "admin":
                log.event(at - timedelta(seconds=rng.uniform(1, 4)), "payment.cancel_requested", order_id, member_id,
                          payment_key=payment["paymentKey"], cancel_amount=amount, reason=reason, requested_by=by)
                log.event(at, "payment.canceled", order_id, member_id, payment_key=payment["paymentKey"],
                          cancel_amount=amount, transaction_key=tx, pg_canceled_at=kst_offset(at))
            log.webhook(at + timedelta(seconds=1), payment)
            cancels.append({"amount": amount, "at": kst_offset(at), "reason": reason, "by": by, "as_no": as_no,
                            "transaction_key": tx})

        truth[order_id] = {"status": payment["status"], "payment_key": payment["paymentKey"], "method": method,
                           "total": total, "balance": payment["balanceAmount"], "failures": failures,
                           "first_requested_at": kst_offset(first), "approved_at": payment["approvedAt"],
                           "cancels": cancels}
    return log, truth


def write_events(log, path):
    """버퍼에서 늦게 쓰인 줄, 수집기가 두 번 보낸 줄, 파일을 바꿀 때 잘린 줄이 섞인다"""
    lines, noise = [], Counter()
    for seq, (at, ev) in enumerate(sorted(log.events, key=lambda e: e[0])):
        text = json.dumps(ev, ensure_ascii=False)
        written = at + timedelta(seconds=rng.uniform(0, 2))
        if rng.random() < 0.015:
            written += timedelta(minutes=rng.uniform(1, 15))
            noise["late"] += 1
        lines.append((written, seq, text))
        if rng.random() < 0.01:
            lines.append((written + timedelta(seconds=rng.uniform(5, 600)), seq, text))
            noise["duplicated"] += 1
    for written, seq, text in rng.sample(lines, 2):
        lines.append((written + timedelta(seconds=1), seq, text[: rng.randint(20, len(text) - 10)]))
        noise["truncated"] += 1
    lines.sort(key=lambda x: (x[0], x[1]))
    path.write_text("".join(text + "\n" for _, _, text in lines), encoding="utf-8")
    return dict(noise)


def write_webhooks(log, path):
    """게이트웨이가 받은 요청을 받은 순서대로 쌓는다. 처리에 실패해 재전송된 웹훅은 여러 번 쌓인다"""
    lines, noise, missing = [], Counter(), []
    by_payment = defaultdict(list)
    for seq, (at, body) in enumerate(log.webhooks):
        by_payment[body["data"]["paymentKey"]].append((at, seq))
    gap = {}  # 같은 결제의 다음 웹훅까지 걸린 시간
    for sent in by_payment.values():
        for (a, s), (b, _) in zip(sent, sent[1:]):
            gap[s] = b - a

    for seq, (at, body) in enumerate(log.webhooks):
        if OUTAGE[0] <= at < OUTAGE[1]:
            missing.append({"order_id": int(body["data"]["orderId"][4:]), "status": body["data"]["status"],
                            "transaction_key": body["data"]["lastTransactionKey"]})
            continue
        retries = rng.choices([0, 1, 2, 3], [94, 4, 1.5, 0.5])[0]
        # 바로 뒤에 다음 웹훅이 있는데 처리에 실패하면, 재전송본이 다음 웹훅보다 늦게 쌓인다
        if seq in gap and gap[seq] < timedelta(minutes=5) and rng.random() < 0.7:
            retries = 2
        received = at + timedelta(seconds=rng.uniform(0.2, 1.5))
        for count in range(retries + 1):
            if count:
                received += timedelta(minutes=RETRY_MINUTES[count - 1])
                noise["duplicated"] += 1
            headers = {"tosspayments-webhook-transmission-id": token(20),
                       "tosspayments-webhook-transmission-retried-count": count}
            lines.append((received, seq, json.dumps({"received_at": utc_z(received), "headers": headers, "body": body},
                                                    ensure_ascii=False)))
    lines.sort(key=lambda x: (x[0], x[1]))
    path.write_text("".join(text + "\n" for _, _, text in lines), encoding="utf-8")

    # 파일의 마지막 줄을 최종 상태로 믿으면 틀리는 결제 수 (createdAt 순서로 봐야 맞다)
    by_file, by_created = {}, {}
    for _, _, text in lines:
        body = json.loads(text)["body"]
        key = body["data"]["paymentKey"]
        by_file[key] = body["data"]["status"]
        if key not in by_created or body["createdAt"] >= by_created[key][0]:
            by_created[key] = (body["createdAt"], body["data"]["status"])
    noise["last_line_wrong"] = sum(1 for k in by_file if by_file[k] != by_created[k][1])
    return {**noise, "missing": missing}


def main():
    orders, items = fetch()
    as_records = json.loads(AS_ANSWERS.read_text())["records"]
    refunds = [r for r in as_records if r["recorded"] == "환불"]
    # AS 엑셀에는 환불로 적었지만 아무도 실제로 취소하지 않은 건
    not_executed = set(rng.sample(sorted(r["as_no"] for r in refunds), N_NOT_EXECUTED))
    as_refunds = defaultdict(list)
    for r in refunds:
        if r["as_no"] not in not_executed:
            as_refunds[r["order_id"]].append(r)

    # AS 기록 없이 PG 관리자 화면에서 상품 하나를 환불한 주문. 웹훅이 끊긴 이틀은 피해서 고른다
    as_orders = {r["order_id"] for r in as_records}
    pool = [o for o in orders if o[3] == "delivered" and o[0] not in as_orders
            and o[4] + timedelta(days=70) < datetime(2025, 11, 1)]
    product_of = defaultdict(list)
    for order_id, product_id, *_ in items:
        product_of[order_id].append(product_id)
    console = {o[0]: rng.choice(product_of[o[0]]) for o in rng.sample(pool, N_CONSOLE)}

    log, truth = simulate(orders, items, as_refunds, console)
    out = DATA_DIR / "logs"
    out.mkdir(exist_ok=True)
    event_noise = write_events(log, out / "payment_events.jsonl")
    webhook_noise = write_webhooks(log, out / "pg_webhooks.jsonl")

    violations = {r["as_no"]: r for r in refunds if r["violation"]}
    paid = [{"as_no": c["as_no"], "order_id": order_id, "amount": c["amount"], "violation": violations[c["as_no"]]["violation"]}
            for order_id, t in truth.items() for c in t.get("cancels", []) if c["as_no"] in violations]
    retried = [t for t in truth.values() if t["failures"] and t["status"] != "ABORTED"]
    minutes = [(datetime.fromisoformat(t["approved_at"]) - datetime.fromisoformat(t["first_requested_at"])).total_seconds() / 60
               for t in retried]
    answers = {
        "today": "2026-11-22",
        "q1_violation_refunds": {"records": sorted(paid, key=lambda p: p["as_no"]), "total": sum(p["amount"] for p in paid),
                                 "not_executed": sorted(set(violations) & not_executed)},
        "q2_mismatch": {
            "as_refund_not_executed": sorted(not_executed),
            "refund_without_record": [{"order_id": order_id, **c} for order_id, t in truth.items()
                                      for c in t.get("cancels", []) if c["by"] == "admin"],
        },
        "q3_retry": {
            "retried_then_approved": len(retried),
            "minutes_to_approval": {"median": round(statistics.median(minutes), 1), "max": round(max(minutes), 1)},
            "abandoned": sum(1 for t in truth.values() if t["status"] == "ABORTED"),
            "approved_then_canceled": sum(1 for o in orders if o[3] == "cancelled" and truth[o[0]]["status"] != "ABORTED"),
        },
        "noise": {"payment_events": event_noise, "pg_webhooks": webhook_noise},
        "orders": {str(k): v for k, v in truth.items()},
    }
    (DATA_DIR / "answers.json").write_text(json.dumps(answers, ensure_ascii=False, indent=2))

    print(f"서버 로그 {sum(1 for _ in open(out / 'payment_events.jsonl'))}줄, "
          f"웹훅 {sum(1 for _ in open(out / 'pg_webhooks.jsonl'))}줄")
    print("최종 상태", dict(Counter(t["status"] for t in truth.values())))
    print("질문 1", answers["q1_violation_refunds"]["total"], "원,", len(paid), "건 / 처리 안 된 위반 환불",
          answers["q1_violation_refunds"]["not_executed"])
    print("질문 2", answers["q2_mismatch"]["as_refund_not_executed"],
          [(r["order_id"], r["amount"]) for r in answers["q2_mismatch"]["refund_without_record"]])
    print("질문 3", answers["q3_retry"])
    print("잡음", event_noise, {k: (len(v) if isinstance(v, list) else v) for k, v in webhook_noise.items()})


if __name__ == "__main__":
    main()
