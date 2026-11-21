"""PDF를 neo4j-graphrag로 읽어 그래프에 넣는다. 같은 파일을 다시 넣어도 결과가 같다

1. 파일, schema, 모델로 해시를 잰다
2. 그래프에 같은 해시가 있으면 건너뛴다 (unchanged)
3. 다르면 옛 노드를 지운다 (공유하는 '텐트' 같은 건 남긴다)
4. neo4j-graphrag로 넣는다 (설계도를 주고, 실패하면 멈춘다)
5. 끝까지 성공하면 해시를 남긴다

"""
import asyncio
import copy
import hashlib
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from neo4j import GraphDatabase
from neo4j_graphrag.embeddings import OpenAIEmbeddings
from neo4j_graphrag.experimental.pipeline.kg_builder import SimpleKGPipeline
from neo4j_graphrag.llm import AnthropicLLM

load_dotenv()

BASE_DIR = Path(__file__).parent.parent
PDF_DIR = BASE_DIR / "data" / "pdfs"
RUNS_DIR = BASE_DIR / "runs"

MODEL = "claude-haiku-5-5"
# 100만 토큰당 달러. 프롬프트 10만 토큰 이하 기준 (platform.claude.com 가격표, 2026-11)
PRICE = {"input": 0.10, "output": 0.50}
KRW_PER_USD = 1400

ISSUES = ["방수 불량", "지퍼 고장", "코팅 벗겨짐", "배송 지연", "구성품 누락", "파손"]

# 라이브러리는 기존 Category, Issue 노드에 잇지 못하고 새로 만든다.
# 이름표가 겹치면 실습 1, 2 노드와 섞이고 Issue.name UNIQUE 에 걸려서 ProductType, Problem 으로 따로 받는다
POLICY_SCHEMA = {
    "node_types": [
        {"label": "Policy", "description": "보증 정책 문서의 한 판",
         "properties": [{"name": "name", "type": "STRING"},
                        {"name": "version", "type": "STRING", "description": "예: 2026"},
                        {"name": "effective_date", "type": "STRING", "description": "시행일, YYYY-MM-DD"}]},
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

# 사양은 비교만 하고 거쳐 갈 일이 없어서 전부 속성이다. 실습 1 의 Product 와 섞이지 않게 Tent 로 받는다
MANUAL_SCHEMA = {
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

# 파일 이름 앞부분으로 문서 종류를 고른다
SCHEMAS = {"warranty_policy": POLICY_SCHEMA, "manual": MANUAL_SCHEMA}

# 라이브러리는 PDF 글만 보고 노드를 새로 만들어서, 실습 1, 2 의 같은 대상에 직접 잇는다.
# 문서를 다시 넣으면 옛 노드와 함께 다리도 지워지니 build 할 때마다 다시 돌린다
LINK_QUERIES = {
    "Tent→Product": """
        MATCH (t:Tent)
        MATCH (p:Product {name: t.name})
        MERGE (t)-[:SAME_AS]->(p)
        RETURN count(*) AS linked""",
    "ProductType→Category": """
        MATCH (t:ProductType)
        MATCH (c:Category {name: t.name})
        MERGE (t)-[:SAME_AS]->(c)
        RETURN count(*) AS linked""",
    "Problem→Issue": """
        MATCH (pr:Problem)
        MATCH (i:Issue {name: pr.name})
        MERGE (pr)-[:SAME_AS]->(i)
        RETURN count(*) AS linked""",
}


class MeteredAnthropicLLM(AnthropicLLM):
    """호출마다 토큰 수를 더해 둔다"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.input_tokens = 0
        self.output_tokens = 0

    async def ainvoke(self, *args, **kwargs):
        response = await super().ainvoke(*args, **kwargs)
        if response.usage:
            self.input_tokens += response.usage.request_tokens or 0
            self.output_tokens += response.usage.response_tokens or 0
        return response


def build_hash(path, schema):
    """파일, 설계도, 모델 중 하나라도 바뀌면 달라진다"""
    h = hashlib.sha256(path.read_bytes())
    h.update(json.dumps(schema, ensure_ascii=False, sort_keys=True).encode())
    h.update(MODEL.encode())
    return h.hexdigest()


def doc_type(path):
    return next((t for t in SCHEMAS if path.name.startswith(t)), None)


def stored_hash(driver, source):
    """이미 넣은 문서면 그때의 해시, 없으면 None. 넣다가 실패한 문서는 해시 없이 남아 있다"""
    records = driver.execute_query(
        "MATCH (d:Document {source: $source}) RETURN d.sha256 AS sha256", source=source
    ).records
    return (True, records[0]["sha256"]) if records else (False, None)


def delete_document(driver, source):
    # 두 판에 다 나오는 '텐트' 같은 엔티티는 다른 문서가 아직 쓰고 있어서, 이 문서에서만 나온 것만 지운다
    driver.execute_query("""
        MATCH (d:Document {source: $source})<-[:FROM_DOCUMENT]-(:Chunk)<-[:FROM_CHUNK]-(e:__Entity__)
        WHERE NOT EXISTS { (e)-[:FROM_CHUNK]->(:Chunk)-[:FROM_DOCUMENT]->(other:Document) WHERE other <> d }
        WITH DISTINCT e
        DETACH DELETE e
    """, source=source)
    driver.execute_query("""
        MATCH (d:Document {source: $source})
        OPTIONAL MATCH (c:Chunk)-[:FROM_DOCUMENT]->(d)
        DETACH DELETE c, d
    """, source=source)


def link(driver):
    return {pair: driver.execute_query(query).records[0]["linked"] for pair, query in LINK_QUERIES.items()}


async def build_one(driver, llm, embedder, path, force=False):
    kind = doc_type(path)
    if kind is None:
        return {"file": path.name, "status": "skipped", "reason": "설계도 없는 문서 종류"}

    source, sha = path.name, build_hash(path, SCHEMAS[kind])
    exists, old_sha = stored_hash(driver, source)
    if exists and old_sha == sha and not force:
        return {"file": source, "status": "unchanged"}
    if exists:
        delete_document(driver, source)

    pipeline = SimpleKGPipeline(
        # 라이브러리가 넘긴 dict 안의 patterns 를 자기 객체로 바꿔 놓아, 다음 파일의 해시가 깨지지 않게 복사본을 준다
        llm=llm, driver=driver, embedder=embedder, schema=copy.deepcopy(SCHEMAS[kind]), from_file=True,
        # 기본값 IGNORE 는 추출에 실패한 청크를 조용히 건너뛰어서, 규칙이 빠져도 알 수 없다
        on_error="RAISE",
    )
    tokens_before = (llm.input_tokens, llm.output_tokens)
    started = time.monotonic()
    await pipeline.run_async(file_path=str(path), document_metadata={"source": source, "doc_type": kind})
    # 해시는 끝까지 성공한 뒤에 남긴다. 중간에 실패하면 해시가 없어서 다음 실행 때 지우고 다시 넣는다
    driver.execute_query("MATCH (d:Document {source: $source}) SET d.sha256 = $sha", source=source, sha=sha)

    return {
        "file": source,
        "status": "replaced" if exists else "added",
        "seconds": round(time.monotonic() - started, 1),
        "input_tokens": llm.input_tokens - tokens_before[0],
        "output_tokens": llm.output_tokens - tokens_before[1],
    }


async def main(paths, force=False):
    llm = MeteredAnthropicLLM(
        model_name=MODEL,
        # 라이브러리가 응답 첫 블록을 글자로 가정해서, 생각 블록이 먼저 오지 않게 끈다
        model_params={"max_tokens": 8000, "thinking": {"type": "disabled"}},
    )
    embedder = OpenAIEmbeddings(model="text-embedding-3-small")
    auth = (os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"])

    results = []
    with GraphDatabase.driver(os.environ["NEO4J_URI"], auth=auth) as driver:
        for path in paths:
            try:
                result = await build_one(driver, llm, embedder, path, force)
            except Exception as e:
                result = {"file": path.name, "status": "failed", "error": f"{type(e).__name__}: {e}"}
            results.append(result)
            print(json.dumps(result, ensure_ascii=False))
        links = link(driver)
        print("다리", json.dumps(links, ensure_ascii=False))

    usd = (llm.input_tokens * PRICE["input"] + llm.output_tokens * PRICE["output"]) / 1_000_000
    summary = {"model": MODEL, "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens,
               "usd": round(usd, 4), "krw": round(usd * KRW_PER_USD, 1), "results": results, "links": links}
    RUNS_DIR.mkdir(exist_ok=True)
    out = RUNS_DIR / f"build_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"토큰 입력 {llm.input_tokens}, 출력 {llm.output_tokens}, 약 {summary['krw']}원. 기록 {out.name}")

    if any(r["status"] == "failed" for r in results):
        sys.exit(1)


if __name__ == "__main__":
    # --force: 해시가 같아도 다시 넣는다. LLM 결과가 매번 다른지 여러 번 재 볼 때 쓴다
    args = [a for a in sys.argv[1:] if a != "--force"]
    targets = [Path(p) for p in args] or sorted(PDF_DIR.glob("*.pdf"))
    asyncio.run(main(targets, force="--force" in sys.argv))
