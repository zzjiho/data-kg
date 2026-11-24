"""실습 4 의 소스: 상담원이 손으로 채운 AS 처리 내역 엑셀"""
import json
from pathlib import Path

from excel_kg import clean as clean_module
from excel_kg import link as link_module
from excel_kg.clean import clean
from excel_kg.link import link, read_graph
from kg_common.source import TableSource

ANSWERS = Path(__file__).parent.parent / "data" / "answers.json"
JUDGE = Path(__file__).parent.parent / "cypher" / "judge.cypher"
AS = ("ASRecord", "as_no")
# (관계, 이을 노드, 표에서 대상 값을 담은 열, 어떤 단서로 찾았는지 담은 열)
LINKS = [
    ("BY_CUSTOMER", ("Customer", "id"), "customer_id", "customer_by"),
    ("ABOUT", ("Product", "id"), "product_id", "product_by"),
    ("FOR_ORDER", ("Order", "id"), "linked_order_id", "order_by"),
    ("FROM_TICKET", ("Ticket", "id"), "ticket_id", None),
    ("HAS_ISSUE", ("Issue", "name"), "issue", None),
]
PROPERTIES = ["reported", "channel", "decision", "handled", "note", "note_kind", "product_text"]
FIELDS = ["customer_id", "product_id", "order_id", "ticket_id", "issue", "decision"]


def plain(value):
    # pandas 를 거친 정수는 numpy 타입일 수 있어서 드라이버가 받는 파이썬 int 로 바꾼다
    return int(value) if hasattr(value, "item") and not isinstance(value, str) else value


class ASRecords(TableSource):
    name = "as_records"
    code_files = [clean_module.__file__, link_module.__file__, __file__]
    # 판정 결과를 AS 노드에 써 두면 다음 질문(실습 5 의 '정책 밖 환불로 나간 돈')이 쿼리 한 줄이 된다.
    # 정책(실습 3)이 바뀌면 결과도 바뀌어서, 넣을 때 한 번이 아니라 빌드할 때마다 다시 판정한다
    links = {"정책 판정": "CALL () {\n" + JUDGE.read_text() + """}
        MATCH (a:ASRecord {as_no: as_no})
        SET a.should = should,
            a.policy_ok = CASE WHEN should IN ['사람 확인', '규칙 없음'] THEN null ELSE should = a.decision END
        RETURN count(*) AS linked"""}

    async def load(self, path, ctx):
        records, _, clean_problems = clean(path)
        linked, link_problems = link(records, read_graph(ctx.driver))
        rows = [{k: plain(v) for k, v in r.items()}
                for r in linked.astype(object).where(linked.notna(), None).to_dict("records")]

        ctx.driver.execute_query("CREATE CONSTRAINT as_record_no IF NOT EXISTS FOR (a:ASRecord) REQUIRE a.as_no IS UNIQUE")
        self.create_document(ctx.driver, path)
        ctx.driver.execute_query("""
            MATCH (d:Document {source: $source})
            UNWIND $rows AS row
            MERGE (a:ASRecord {as_no: row.as_no})
            SET a += row.props
            MERGE (a)-[:FROM_DOCUMENT]->(d)
        """, source=path.name, rows=[{"as_no": r["as_no"], "props": {k: r[k] for k in PROPERTIES}} for r in rows])

        # 상담 글에 없던 불만(프레임 휨 등)도 불만 종류라 Issue 로 만든다. 다른 소스도 쓰는 노드라 문서에는 붙이지 않는다
        ctx.driver.execute_query("UNWIND $names AS name MERGE (:Issue {name: name})",
                                 names=sorted({r["issue"] for r in rows if r["issue"]}))
        linked_counts = {}
        for rel, end, column, by in LINKS:
            pairs = [{"from": r["as_no"], "to": r[column], "by": r[by] if by else None}
                     for r in rows if r[column] is not None]
            linked_counts[rel] = self.connect(ctx.driver, AS, rel, end, pairs)
        # 같은 상품을 두 번 산 고객은 어느 주문인지 몰라서, 하나를 찍지 않고 후보를 다 잇는다
        maybe = [{"from": r["as_no"], "to": plain(o), "by": r["order_by"]} for r in rows for o in r["order_candidates"]]
        linked_counts["MAYBE_FOR_ORDER"] = self.connect(ctx.driver, AS, "MAYBE_FOR_ORDER", ("Order", "id"), maybe)
        return {"records": len(rows), "links": linked_counts, "problems": clean_problems + link_problems}

    def expected(self):
        records = json.loads(ANSWERS.read_text())["records"]
        return {r["as_no"]: {"customer_id": r["customer_id"], "product_id": r["product_id"], "order_id": r["order_id"],
                             "ticket_id": r["ticket_id"], "issue": r["issue"], "decision": r["recorded"]}
                for r in records}

    def actual(self, driver):
        records = driver.execute_query("""
            MATCH (a:ASRecord)
            OPTIONAL MATCH (a)-[:BY_CUSTOMER]->(c:Customer)
            OPTIONAL MATCH (a)-[:ABOUT]->(p:Product)
            OPTIONAL MATCH (a)-[:FOR_ORDER]->(o:Order)
            OPTIONAL MATCH (a)-[:FROM_TICKET]->(t:Ticket)
            OPTIONAL MATCH (a)-[:HAS_ISSUE]->(i:Issue)
            OPTIONAL MATCH (a)-[:MAYBE_FOR_ORDER]->(m:Order)
            WITH a, c, p, o, t, i, collect(m.id) AS candidates
            RETURN a.as_no AS as_no, c.id AS customer_id, p.id AS product_id, t.id AS ticket_id,
                   i.name AS issue, a.decision AS decision,
                   CASE WHEN o IS NULL AND size(candidates) > 0 THEN '후보 ' + apoc.text.join([x IN candidates | toString(x)], ', ')
                        ELSE o.id END AS order_id
        """).records
        return [(r["as_no"], {f: r[f] for f in FIELDS}) for r in records]

    def group(self, key):
        return key.split("-")[1]  # 접수 연도


SOURCES = [ASRecords()]
