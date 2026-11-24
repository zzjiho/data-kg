"""실습 5 의 소스: 결제 서버 로그와 PG 웹훅

그래프에는 질문에 필요한 단위(결제, 환불, 실패한 시도)만 노드로 넣는다.
원본 이벤트는 증적으로 로그 파일에 그대로 두고, 노드에는 원본을 찾아갈 event_id 와 거래 키를 남긴다.
"""
import json
from pathlib import Path

from kg_common.source import TableSource
from log_kg import clean as clean_module
from log_kg import link as link_module
from log_kg.link import link_logs, link_refunds

ANSWERS = Path(__file__).parent.parent / "data" / "answers.json"
CONSTRAINTS = [
    "CREATE CONSTRAINT payment_key IF NOT EXISTS FOR (p:Payment) REQUIRE p.payment_key IS UNIQUE",
    "CREATE CONSTRAINT cancel_tx IF NOT EXISTS FOR (c:Cancel) REQUIRE c.transaction_key IS UNIQUE",
    "CREATE CONSTRAINT failed_attempt_event IF NOT EXISTS FOR (f:FailedAttempt) REQUIRE f.event_id IS UNIQUE",
]


class PaymentLogs(TableSource):
    name = "payment_events"
    companions = ["pg_webhooks.jsonl"]
    code_files = [clean_module.__file__, link_module.__file__, __file__]

    async def load(self, path, ctx):
        result = link_logs(path.parent)
        payments, cancels, failures = result["payments"], result["cancels"], result["failures"]
        for query in CONSTRAINTS:
            ctx.driver.execute_query(query)
        self.create_document(ctx.driver, path)

        written = {
            "Payment": self.write_nodes(ctx.driver, path, "Payment", "payment_key",
                                        [{"key": p["payment_key"], "props": p["props"]} for p in payments]),
            "Cancel": self.write_nodes(ctx.driver, path, "Cancel", "transaction_key",
                                       [{"key": c["transaction_key"], "props": c["props"]} for c in cancels]),
            "FailedAttempt": self.write_nodes(ctx.driver, path, "FailedAttempt", "event_id",
                                              [{"key": f["event_id"], "props": f["props"]} for f in failures]),
        }
        linked = {
            "PAID_BY": self.connect(ctx.driver, ("Order", "id"), "PAID_BY", ("Payment", "payment_key"),
                                    [{"from": p["order_id"], "to": p["payment_key"], "by": None} for p in payments]),
            "CANCELED_BY": self.connect(ctx.driver, ("Payment", "payment_key"), "CANCELED_BY", ("Cancel", "transaction_key"),
                                        [{"from": c["payment_key"], "to": c["transaction_key"], "by": None} for c in cancels]),
            "FAILED": self.connect(ctx.driver, ("Order", "id"), "FAILED", ("FailedAttempt", "event_id"),
                                   [{"from": f["order_id"], "to": f["event_id"], "by": None} for f in failures]),
        }
        cleaned = result["cleaned"]
        return {"nodes": written, "links": linked, "clean": cleaned["stats"],
                "problems": cleaned["problems"],
                "reconcile": {k: len(v) for k, v in cleaned["reconcile"].items()}}

    def relink(self, driver):
        # AS 와 환불의 짝은 AS 노드가 실습 4 에서 지워졌다 다시 생겨도 남아 있게 빌드할 때마다 새로 긋는다
        driver.execute_query("MATCH (:ASRecord)-[r:REFUNDED_BY]->(:Cancel) DELETE r")
        links, problems = link_refunds(driver)
        linked = self.connect(driver, ("ASRecord", "as_no"), "REFUNDED_BY", ("Cancel", "transaction_key"), links)
        return {"AS→환불": linked, "AS 환불 중 결제 로그에 없음": len(problems)}

    def expected(self):
        answers = json.loads(ANSWERS.read_text())
        orders = {("주문", int(k)): {
            "status": t["status"],
            "amount": None if t["status"] == "ABORTED" else t["total"],
            "balance": t.get("balance"),
            "failures": len(t["failures"]),
            "cancels": len(t.get("cancels", [])),
        } for k, t in answers["orders"].items()}
        as_records = json.loads((ANSWERS.parents[2] / "practice_04_excel" / "data" / "answers.json").read_text())["records"]
        refunded = {c["as_no"]: c["transaction_key"] for t in answers["orders"].values() for c in t.get("cancels", [])
                    if c["as_no"]}
        refunds = {("AS 환불", r["as_no"]): refunded.get(r["as_no"]) for r in as_records if r["recorded"] == "환불"}
        return orders | refunds

    def actual(self, driver):
        orders = driver.execute_query("""
            MATCH (o:Order)
            OPTIONAL MATCH (o)-[:PAID_BY]->(p:Payment)
            WITH o, p, COUNT { (o)-[:FAILED]->(:FailedAttempt) } AS failures,
                 COUNT { (p)-[:CANCELED_BY]->(:Cancel) } AS cancels
            RETURN o.id AS id, coalesce(p.status, 'ABORTED') AS status, p.amount AS amount, p.balance AS balance,
                   failures, cancels
        """).records
        refunds = driver.execute_query("""
            MATCH (a:ASRecord {decision: '환불'})
            OPTIONAL MATCH (a)-[:REFUNDED_BY]->(c:Cancel)
            RETURN a.as_no AS as_no, c.transaction_key AS tx
        """).records
        return ([(("주문", r["id"]), {f: r[f] for f in ["status", "amount", "balance", "failures", "cancels"]})
                 for r in orders]
                + [(("AS 환불", r["as_no"]), r["tx"]) for r in refunds])

    def describe(self, key):
        return f"{key[0]} {key[1]}"

    def group(self, key):
        return key[0]


SOURCES = [PaymentLogs()]
