"""실습 3 의 소스: 보증 정책 PDF 와 텐트 사용설명서 PDF"""
import json
from pathlib import Path

from kg_common.source import PdfSource

ANSWERS = Path(__file__).parent.parent / "data" / "answers.json"
ISSUES = ["방수 불량", "지퍼 고장", "코팅 벗겨짐", "배송 지연", "구성품 누락", "파손"]


class WarrantyPolicy(PdfSource):
    name = "warranty_policy"

    # 라이브러리는 기존 Category, Issue 노드에 잇지 못하고 새로 만든다.
    # 이름표가 겹치면 실습 1, 2 노드와 섞이고 Issue.name UNIQUE 에 걸려서 ProductType, Problem 으로 따로 받는다
    schema = {
        "node_types": [
            {"label": "Policy", "description": "보증 정책 문서의 한 판",
             "properties": [{"name": "name", "type": "STRING"},
                            {"name": "version", "type": "STRING", "description": "예: 2026"},
                            {"name": "effective_date", "type": "STRING", "description": "시행일, YYYY-MM-DD"},
                            # 실습 4 판정에서 이 조항을 몰라 정상 환불을 위반으로 잡아서 더했다
                            {"name": "repeat_refund_count", "type": "INTEGER",
                             "description": "같은 상품, 같은 불만을 이 횟수 이상 신고하면 교환 대신 환불을 제안한다는 "
                                            "반복 신고 조항의 횟수. 조항이 없으면 비움"}]},
            # '표의 한 줄' 이라고 적었더니 '프라이팬, 냄비' 같은 줄에서 상품 하나만 뽑아 규칙 4개가 두 번 다 빠졌다
            {"label": "WarrantyRule", "description": "상품 종류 하나와 불만 하나에 대한 보증 규칙. "
                                                      "표 한 칸에 상품이 여럿이면('프라이팬, 냄비') 상품마다 따로 만든다. "
                                                      "보증 기간이 숫자가 아니어도('유통기한 안') 규칙은 만들고 기간은 비운다",
             "properties": [{"name": "name", "type": "STRING", "description": "예: 2026 텐트 방수 불량"},
                            {"name": "period_months", "type": "INTEGER", "description": "보증 기간을 개월로. 일 단위면 비움"},
                            {"name": "period_days", "type": "INTEGER", "description": "신고 기한이 일 단위일 때"},
                            {"name": "remedy", "type": "STRING", "description": "무상 교환, 무상 수리 같은 처리"}]},
            {"label": "ProductType", "description": "보증 대상 상품 종류. 텐트, 침낭처럼 문서에 적힌 소분류 이름 그대로. "
                                                     "'모든 상품'이면 이름을 '공통'으로"},
            {"label": "Problem", "description": f"불만 종류. 가능하면 {', '.join(ISSUES)} 중 하나로, 그 밖이면 문서에 적힌 이름 그대로"},
        ],
        "relationship_types": ["IN_VERSION", "FOR_PRODUCT_TYPE", "FOR_PROBLEM"],
        "patterns": [
            ("WarrantyRule", "IN_VERSION", "Policy"),
            ("WarrantyRule", "FOR_PRODUCT_TYPE", "ProductType"),
            ("WarrantyRule", "FOR_PROBLEM", "Problem"),
        ],
        "additional_node_types": False,
        "additional_relationship_types": False,
        "additional_patterns": False,
    }

    links = {
        # '공통' 은 맞는 카테고리가 없어서 안 이어진다
        "ProductType→Category": """
            MATCH (t:ProductType)
            MATCH (c:Category {name: t.name})
            MERGE (t)-[:SAME_AS]->(c)
            RETURN count(*) AS linked""",
        # 상담 글에 없던 불만(프레임 휨 등)은 Issue 가 없어서 안 이어진다
        "Problem→Issue": """
            MATCH (pr:Problem)
            MATCH (i:Issue {name: pr.name})
            MERGE (pr)-[:SAME_AS]->(i)
            RETURN count(*) AS linked""",
    }

    def expected(self):
        policies = json.loads(ANSWERS.read_text())["policies"]
        rules = {(year, r["product_type"], r["problem"]): (r["period_months"], r["period_days"])
                 for year, p in policies.items() for r in p["rules"]}
        # 7.3 반복 신고 조항은 '세 번 이상' 이라 3, 조항이 없는 판은 None
        repeat = {(year, "정책", "반복 신고 환불"): 3 if p["repeat_refund"] else None for year, p in policies.items()}
        return rules | repeat

    def actual(self, driver):
        # 관계가 빠진 규칙도 null 로 남겨야 '규칙 빠짐' 과 '연결 빠짐' 을 구분할 수 있다
        records = driver.execute_query("""
            MATCH (r:WarrantyRule)-[:IN_VERSION]->(p:Policy)
            OPTIONAL MATCH (r)-[:FOR_PRODUCT_TYPE]->(t:ProductType)
            OPTIONAL MATCH (r)-[:FOR_PROBLEM]->(pr:Problem)
            RETURN p.version AS version, t.name AS product_type, pr.name AS problem,
                   r.period_months AS period_months, r.period_days AS period_days
        """).records
        policies = driver.execute_query(
            "MATCH (p:Policy) RETURN p.version AS version, p.repeat_refund_count AS count").records
        return ([((r["version"], r["product_type"], r["problem"]), (r["period_months"], r["period_days"]))
                 for r in records]
                + [((r["version"], "정책", "반복 신고 환불"), r["count"]) for r in policies])

    def describe(self, key):
        return f"{key[1]} / {key[2]}"

    def group(self, key):
        return key[0]


class Manual(PdfSource):
    name = "manual"
    fields = ["name", "capacity", "weight_kg", "fly_waterproof_mm", "floor_waterproof_mm",
              "fly_material", "floor_material", "pole", "setup_minutes"]

    # 사양은 비교만 하고 거쳐 갈 일이 없어서 전부 속성이다. 실습 1 의 Product 와 섞이지 않게 Tent 로 받는다
    schema = {
        "node_types": [
            {"label": "Tent", "description": "사용설명서가 설명하는 텐트 한 종류",
             "properties": [{"name": "name", "type": "STRING", "description": "설명서 제목의 상품 이름. 예: 콜맨 맥스 텐트"},
                            {"name": "model_no", "type": "STRING", "description": "예: CM-T002"},
                            {"name": "capacity", "type": "INTEGER", "description": "수용 인원"},
                            {"name": "weight_kg", "type": "FLOAT"},
                            {"name": "fly_waterproof_mm", "type": "INTEGER", "description": "플라이 방수 등급, mm 숫자만"},
                            {"name": "floor_waterproof_mm", "type": "INTEGER", "description": "바닥 방수 등급, mm 숫자만"},
                            {"name": "fly_material", "type": "STRING"},
                            {"name": "floor_material", "type": "STRING"},
                            {"name": "pole", "type": "STRING", "description": "폴 소재"},
                            {"name": "setup_minutes", "type": "INTEGER", "description": "설치 시간, 분"}]},
        ],
        "relationship_types": [],
        "patterns": [],
        "additional_node_types": False,
        "additional_relationship_types": False,
        "additional_patterns": False,
    }

    links = {
        # 이름은 띄어쓰기만 달라도 안 맞아서, 양쪽에 다 있는 모델 번호로 잇는다
        "Tent→Product": """
            MATCH (t:Tent)
            MATCH (p:Product {model_no: t.model_no})
            MERGE (t)-[:SAME_AS]->(p)
            RETURN count(*) AS linked""",
    }

    def expected(self):
        # 이름은 LLM 이 띄어쓰기만 달리 적어도 다른 텐트가 되어서, 열쇠는 모델 번호로 한다
        manuals = json.loads(ANSWERS.read_text())["manuals"]
        return {m["model_no"]: {f: m[f] for f in self.fields} for m in manuals}

    def actual(self, driver):
        records = driver.execute_query("MATCH (t:Tent) RETURN t.model_no AS model_no, properties(t) AS props").records
        return [(r["model_no"], {f: r["props"].get(f) for f in self.fields}) for r in records]


SOURCES = [WarrantyPolicy(), Manual()]
