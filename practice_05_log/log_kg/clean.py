"""결제 서버 로그와 PG 웹훅을 그래프에 넣기 좋은 표로 정리한다

규칙
  1. 중복: 서버 로그는 event_id 로, 웹훅은 결제 키 + 거래 키로 하나만 남긴다
  2. 순서: 파일에 쓰인 순서가 아니라 일어난 시각으로 정렬한다
  3. 시간대: 모든 시각을 한국 시간(+09:00)으로 맞춘다
  4. 못 읽는 줄은 버리지 않고 보고하고, 끝내 안 온 웹훅은 서버 로그와 맞춰 봐서 찾는다

uv run python -m log_kg.clean
"""
import json
import re
from pathlib import Path

import pandas as pd

LOGS = Path(__file__).parent.parent / "data" / "logs"
KST = "Asia/Seoul"


def read_jsonl(path):
    """한 줄에 JSON 하나. 못 읽는 줄은 줄 번호와 함께 따로 모은다"""
    rows, problems = [], []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        try:
            rows.append({**json.loads(line), "_line": n})
        except json.JSONDecodeError:
            problems.append({"file": path.name, "line": n, "reason": "JSON 이 중간에 잘림", "text": line[:60]})
    return rows, problems


def late_lines(times):
    """파일 순서로 읽을 때, 앞줄보다 이른 시각이 찍힌 줄 수"""
    return int((times < times.cummax()).sum())


def clean_events(path=LOGS / "payment_events.jsonl"):
    rows, problems = read_jsonl(path)
    df = pd.DataFrame(rows).sort_values("_line")
    before = len(df)
    df = df.drop_duplicates(subset="event_id")  # 로그 수집기가 같은 줄을 두 번 보낸 것
    df["at"] = pd.to_datetime(df["occurred_at"], utc=True).dt.tz_convert(KST)  # 서버는 UTC(Z) 로 찍는다
    for col in ["pg_approved_at", "pg_canceled_at"]:
        df[col] = pd.to_datetime(df[col], utc=True).dt.tz_convert(KST)  # PG 가 준 시각은 +09:00
    stats = {"lines": before + len(problems), "duplicated": before - len(df), "late": late_lines(df["at"]),
             "unreadable": len(problems)}
    return df.sort_values(["at", "_line"]).reset_index(drop=True), stats, problems


def order_id(value):
    if not (m := re.fullmatch(r"ORD-(\d+)", value)):
        raise ValueError(f"주문 번호 형식을 모름: {value}")
    return int(m[1])


def clean_webhooks(path=LOGS / "pg_webhooks.jsonl"):
    rows, problems = read_jsonl(path)
    flat = []
    for r in rows:
        body, data = r["body"], r["body"]["data"]
        # 취소 웹훅에는 지금까지의 취소가 다 들어 있어서, 이번 거래 키와 같은 것이 이번 취소다
        cancel = next((c for c in data["cancels"] or [] if c["transactionKey"] == data["lastTransactionKey"]), {})
        flat.append({
            "payment_key": data["paymentKey"], "transaction_key": data["lastTransactionKey"],
            "order_id": order_id(data["orderId"]), "status": data["status"], "method": data["method"],
            "total": data["totalAmount"], "balance": data["balanceAmount"], "approved_at": data["approvedAt"],
            "cancel_amount": cancel.get("cancelAmount"), "cancel_reason": cancel.get("cancelReason"),
            "canceled_at": cancel.get("canceledAt"), "created_at": body["createdAt"], "received_at": r["received_at"],
            "_line": r["_line"],
        })
    df = pd.DataFrame(flat).sort_values("_line")
    before = len(df)
    # 재전송본은 transmission-id 가 매번 새로 붙고 이 웹훅에는 이벤트 ID 가 없어서, 결제 키와 거래 키로 거른다
    df = df.drop_duplicates(subset=["payment_key", "transaction_key"])
    df["created_at"] = pd.to_datetime(df["created_at"]).dt.tz_localize(KST)  # 시간대 표시가 없으면 한국 시간
    df["received_at"] = pd.to_datetime(df["received_at"], utc=True).dt.tz_convert(KST)
    for col in ["approved_at", "canceled_at"]:
        df[col] = pd.to_datetime(df[col], utc=True).dt.tz_convert(KST)
    stats = {"lines": before + len(problems), "duplicated": before - len(df), "late": late_lines(df["created_at"]),
             "unreadable": len(problems)}
    return df.sort_values(["created_at", "_line"]).reset_index(drop=True), stats, problems


def reconcile(events, webhooks):
    """서버 로그와 웹훅을 맞춰 본다. 한쪽에만 있는 승인, 취소를 찾는다"""
    approved = set(events.loc[events["type"] == "payment.approved", "payment_key"])
    done = set(webhooks.loc[webhooks["status"] == "DONE", "payment_key"])
    canceled = set(events.loc[events["type"] == "payment.canceled", "transaction_key"])
    hooked = set(webhooks.loc[webhooks["status"] != "DONE", "transaction_key"])
    return {
        "승인 웹훅이 안 옴": sorted(approved - done),
        "취소 웹훅이 안 옴": sorted(canceled - hooked),
        "서버를 거치지 않은 취소": sorted(hooked - canceled),
    }


def clean(logs=LOGS):
    events, event_stats, event_problems = clean_events(logs / "payment_events.jsonl")
    webhooks, webhook_stats, webhook_problems = clean_webhooks(logs / "pg_webhooks.jsonl")
    return {"events": events, "webhooks": webhooks, "stats": {"payment_events": event_stats, "pg_webhooks": webhook_stats},
            "problems": event_problems + webhook_problems, "reconcile": reconcile(events, webhooks)}


if __name__ == "__main__":
    result = clean()
    for name, s in result["stats"].items():
        print(f"{name}: {s['lines']}줄 → 중복 {s['duplicated']}, 못 읽음 {s['unreadable']}, "
              f"시각이 앞줄보다 이른 줄 {s['late']} → 정리 후 {s['lines'] - s['duplicated'] - s['unreadable']}건")
    for p in result["problems"]:
        print(f"  못 읽음 {p['file']} {p['line']}줄  {p['text']!r}")
    for kind, keys in result["reconcile"].items():
        print(f"{kind} {len(keys)}건")
